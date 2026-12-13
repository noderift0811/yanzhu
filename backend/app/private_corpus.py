"""用户私有语料：1-3 份 md，复用 knowledge.py 的 BM25-lite 索引。

设计约束（评审口径）：
- 内置 4 份语料仍是「底线层」，私有语料只作补充，不能顶掉安全/护栏条目。
- 恶意私有语料（含越界话术）只进入生成证据、永远不绕过 guard：validate 步骤照扫。
- 每个用户最多 3 份，每份 20000 字，按 ## 标题切段，不落文件、只进 SQLite。

检索合并策略：
1) 内置语料先检索，其中带安全标签的命中（crisis-resources / no-diagnosis 等）
   作为护栏条目优先占位；
2) 私有语料命中按分数排列，但最多占 top_k-1 席，保证内置证据始终在场；
3) 每条 hit 带 source: builtin | private，Agent 时间线可解释证据来源。
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from .errors import ApiError
from .pipeline import knowledge as kb

MAX_DOCS = 3
MAX_CHARS = 20_000
_SAFETY_TAGS = {"安全", "危机", "求助", "热线", "边界", "免责", "医疗", "非专业", "自伤", "轻生"}
_HEADING = re.compile(r"^#{1,4}\s+(.+)$", re.M)


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def split_markdown(text: str) -> List[Dict[str, str]]:
    """按标题切段：没有标题就按空行切；每段是一条可检索证据。"""
    clean = (text or "").replace("\r\n", "\n").strip()
    if not clean:
        return []
    chunks: List[Tuple[str, str]] = []
    matches = list(_HEADING.finditer(clean))
    if matches:
        for i, m in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(clean)
            body = clean[m.end():end].strip()
            if body:
                chunks.append((m.group(1).strip()[:40], body[:MAX_CHARS]))
    else:
        for block in re.split(r"\n\s*\n", clean):
            b = block.strip()
            if b:
                chunks.append((b.split("\n", 1)[0][:40], b[:MAX_CHARS]))
    if not chunks:
        return []
    digest = hashlib.sha1(clean.encode("utf-8")).hexdigest()[:8]
    return [
        {
            "id": f"private-{digest}-{i}",
            "title": title,
            "text": body,
            "tags": ["私有语料", title],
        }
        for i, (title, body) in enumerate(chunks[:50])
    ]


def add(conn: sqlite3.Connection, user_id: str, title: str, content: str) -> Dict[str, Any]:
    # 先校验内容再查数量：空语料该报「内容为空」，而不是被上限挡住说成「满了」
    clean = (content or "").strip()
    if not clean or len(clean) > MAX_CHARS:
        raise ApiError(400, "CORPUS_INVALID", f"语料需为 1-{MAX_CHARS} 字的 markdown 文本")
    entries = split_markdown(clean)
    if not entries:
        raise ApiError(400, "CORPUS_INVALID", "没有解析到有效段落")
    count = conn.execute(
        "SELECT COUNT(*) c FROM user_corpus WHERE user_id=?", (user_id,)
    ).fetchone()["c"]
    if count >= MAX_DOCS:
        raise ApiError(409, "CORPUS_LIMIT", f"最多只能存 {MAX_DOCS} 份私有语料，请先删除一份")
    doc_id = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO user_corpus (id, user_id, title, content, entry_count, created_at)"
        " VALUES (?,?,?,?,?,?)",
        (doc_id, user_id, (title or "我的语料").strip()[:40], clean, len(entries), _utcnow()),
    )
    return {
        "id": doc_id,
        "title": (title or "我的语料").strip()[:40],
        "entry_count": len(entries),
        "created_at": _utcnow(),
    }


def remove(conn: sqlite3.Connection, user_id: str, doc_id: str) -> bool:
    cur = conn.execute("DELETE FROM user_corpus WHERE id=? AND user_id=?", (doc_id, user_id))
    return bool(cur.rowcount)


def list_docs(conn: sqlite3.Connection, user_id: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, title, entry_count, created_at FROM user_corpus"
        " WHERE user_id=? ORDER BY created_at DESC", (user_id,)
    ).fetchall()
    return [dict(r) for r in rows]


def entries_of(conn: sqlite3.Connection, user_id: str) -> List[Dict[str, Any]]:
    rows = conn.execute("SELECT content FROM user_corpus WHERE user_id=?", (user_id,)).fetchall()
    out: List[Dict[str, Any]] = []
    for r in rows:
        out.extend(split_markdown(r["content"]))
    return out


def is_safety_hit(hit: Dict[str, Any]) -> bool:
    tags = set(hit.get("tags") or [])
    return bool(tags & _SAFETY_TAGS)


def retrieve(
    query: str,
    top_k: int = 3,
    preset_id: Optional[str] = None,
    private_entries: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """内置 + 私有合并检索；护栏命中优先保底，私有最多占 top_k-1 席。"""
    q = kb.expand_query((query or "").strip())
    if q and preset_id and kb.has_scene(preset_id):
        q = " ".join([q, " ".join(kb.get_preset(preset_id).get("retrieve_anchors") or [])])
    counts: Dict[str, int] = {}
    for t in kb._tokenize(q):
        counts[t] = counts.get(t, 0) + 1
    if not counts:
        return []

    builtin = kb.retrieve(query, top_k=max(top_k * 3, 8), preset_id=preset_id)
    for h in builtin:
        h["source"] = "builtin"
    private: List[Dict[str, Any]] = []
    if private_entries:
        index = kb._build_index(private_entries)
        private = kb._score_scene(index, counts, "private")
        private = kb.rerank_hits(query, private)
        for h in private:
            h["source"] = "private"

    limit = max(0, top_k)
    if limit == 0:
        return []
    # 分数跨索引不可比（内置 12 条 / 私有 2 条，idf 与 avgdl 都不同），
    # 不能把两组分数直接排序。改用固定席位：护栏保底 + 私有最高分 + 内置补齐。
    # 内置语料是底线层，必须留至少 1 席；私有语料不能覆盖护栏。
    guards = [h for h in builtin if is_safety_hit(h)]
    out: List[Dict[str, Any]] = guards[:1]  # 只保底最高分的一条护栏
    # 私有语料最多 limit-1 席，且内置至少留 1 席
    private_cap = max(0, limit - 1 - len(out)) if limit > 1 else 0
    out.extend(private[:private_cap])
    for h in builtin:
        if len(out) >= limit:
            break
        if h["id"] not in {x["id"] for x in out}:
            out.append(h)
    return out[:limit]
