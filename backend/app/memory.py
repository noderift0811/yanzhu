"""长记忆事实卡：把用户提过的关键背景跨会话记住（B5）。

问题：chat_history_window=20 只取最近 20 条，聊过 10 轮后 AI 会忘掉
「我妈下周手术」「我下月六级」这类关键背景，陪伴感断层。

方案：每轮用户消息经确定性规则提取一句关键事实，存 persona 维度（跨会话），
最多 10 条短句拼进 system_prompt。不调模型、不占用户配额、不重写人设。
用户可在人格页查看/删除每张卡——「ta 记住的事」始终可见可控。

为什么用规则不做 LLM 提炼：比赛阶段 chat 是同步 SSE，异步抽取要引入后台
任务与竞态；规则提取零延迟、可测试、无外部依赖，且事实句本身就是用户原话，
不会幻觉出没说过的内容。真正的语义提炼留作后续演进。
"""
from __future__ import annotations

import re
import sqlite3
from typing import Any, Dict, List

MAX_FACTS = 10
MAX_LEN = 30

# 关键信号：时间锚点 / 计划 / 身体状况 / 重要关系 / 强情绪声明。
# 命中其一才记，避免把「嗯」「好的」这类噪声塞满 10 条预算。
_SIGNALS = re.compile(
    r"(下周|下周[一二三四五六日末]|下个月|明天|后天|今晚|这周|月底|年底|"
    r"考试|六级|四级|面试|手术|检查|住院|复查|吃药|"
    r"我妈|我爸|妈妈|爸爸|女朋友|男朋友|老公|老婆|孩子|"
    r"我要|我打算|我准备|我决定|我要去|我打算去|"
    r"最(近|怕|想)|一直|总是|忘不了)"
)
_SENT_SPLIT = re.compile(r"[。！？!?；;\n]+")
# 句内再按逗号切：只留含信号的那半，去掉「我有点慌」这类情绪尾巴，事实更干净。
_PHRASE_SPLIT = re.compile(r"[，,、]+")
_NEGATED_FACT = re.compile(r"(?:不想|不打算|不准备|没打算|取消|推迟|不去)[^。；！？]{0,12}$")


def extract_fact(text: str) -> str:
    """从一条用户消息里提炼一句值得记住的事实；没有则返回空串。

    优先取命中信号的句子；整句超过 MAX_LEN 时从命中点往前截，保留主语与信号。
    """
    s = (text or "").strip()
    if not s:
        return ""
    for sentence in _SENT_SPLIT.split(s):
        # 先取含信号的小句（逗号切分），避免把「我有点慌」这类情绪尾巴记成事实
        phrase = ""
        for part in _PHRASE_SPLIT.split(sentence):
            part = part.strip()
            if _SIGNALS.search(part):
                phrase = part
                break
        if not phrase:
            continue
        if _NEGATED_FACT.search(sentence):
            continue
        if len(phrase) <= MAX_LEN:
            return phrase
        m = _SIGNALS.search(phrase)
        start = max(0, (m.start() if m else 0) - 12)
        return phrase[start:start + MAX_LEN].strip()
    return ""


def record_fact(conn: sqlite3.Connection, persona_id: str, user_text: str) -> bool:
    """写入一条事实（幂等去重）。返回是否真的新增。"""
    fact = extract_fact(user_text)
    if not fact:
        return False
    exists = conn.execute(
        "SELECT 1 FROM persona_memories WHERE persona_id=? AND fact=?", (persona_id, fact)
    ).fetchone()
    if exists:
        return False
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn.execute(
        "INSERT INTO persona_memories (persona_id, fact, created_at) VALUES (?,?,?)",
        (persona_id, fact, now),
    )
    # 超出预算时删最早的一条，保证 system_prompt 里的记忆块始终短小。
    rows = conn.execute(
        "SELECT id FROM persona_memories WHERE persona_id=? ORDER BY id ASC", (persona_id,)
    ).fetchall()
    if len(rows) > MAX_FACTS:
        for r in rows[:len(rows) - MAX_FACTS]:
            conn.execute("DELETE FROM persona_memories WHERE id=?", (r["id"],))
    return True


def list_facts(conn: sqlite3.Connection, persona_id: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, fact, created_at FROM persona_memories WHERE persona_id=? ORDER BY id ASC",
        (persona_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def delete_fact(conn: sqlite3.Connection, persona_id: str, fact_id: int) -> bool:
    cur = conn.execute(
        "DELETE FROM persona_memories WHERE id=? AND persona_id=?", (fact_id, persona_id)
    )
    return cur.rowcount > 0


def memory_clause(conn: sqlite3.Connection, persona_id: str) -> str:
    facts = [r["fact"] for r in conn.execute(
        "SELECT fact FROM persona_memories WHERE persona_id=? ORDER BY id ASC", (persona_id,)
    ).fetchall()]
    if not facts:
        return ""
    lines = "\n".join(f"- {f}" for f in facts)
    return f"【你记住的关于对方的事】这些是对方告诉过你的，可自然提及，别像复述档案：\n{lines}"
