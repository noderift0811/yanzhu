"""B5 验收：长期记忆事实卡（跨会话记住 / 注入 system_prompt / 可删除 / 不占配额）。

进程内 TestClient + 临时 SQLite，不需要 8100 服务：
    python memory_test.py
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone

_TMP = tempfile.mkdtemp(prefix="yz-memory-")
os.environ["DB_PATH"] = os.path.join(_TMP, "test.db")
os.environ["RATE_LIMIT_DISABLED"] = "true"

from fastapi.testclient import TestClient  # noqa: E402

from app.db import db_session  # noqa: E402
from app.main import app  # noqa: E402
from app.memory import MAX_FACTS, extract_fact, memory_clause, record_fact  # noqa: E402

passed = failed = 0


def check(cond, name, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"[PASS] {name}{(' | ' + extra) if extra else ''}")
    else:
        failed += 1
        print(f"[FAIL] {name}{(' | ' + extra) if extra else ''}")


# ── 1. 规则提取 ───────────────────────────────────────────────
print("\n=== 1. 事实提取 ===")
check(extract_fact("我妈下周要做手术，我有点慌") == "我妈下周要做手术", "提取手术计划", extract_fact("我妈下周要做手术，我有点慌"))
check(extract_fact("下个月要考六级") == "下个月要考六级", "提取考试计划")
check(extract_fact("嗯，好的") == "", "噪声不记录")
check(extract_fact("") == "", "空文本不记录")
check(extract_fact("我不准备下周做手术") == "", "否定计划不记录")
check(len(extract_fact("我爸下周要去医院做一个非常详细的全身检查顺便复查一下上次的结果")) <= 30, "长句截断到 30 字内")

SPEC = {
    "name": "阿念", "system_prompt": "你是安静的笔友。", "opening_message": "你来啦。",
    "page_copy": {"title": "信箱", "greeting": "来了", "input_placeholder": "写点什么"},
    "theme": {}, "skeleton_id": "diary",
}

with TestClient(app) as client:
    user = f"mem{int(time.time()) % 1000000}"
    reg = client.post("/api/auth/register", json={"username": user, "password": "test123456"})
    token = reg.json()["access_token"]
    H = {"Authorization": f"Bearer {token}"}
    uid = client.get("/api/auth/me", headers=H).json()["id"]
    client.post("/api/auth/scene", json={"scene": "care"}, headers=H)
    pid = str(uuid.uuid4())
    t = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with db_session() as conn:
        conn.execute(
            "INSERT INTO personas (id,user_id,name,keywords_json,brief_json,spec_json,skeleton_id,"
            " theme_json,status,scene_id,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (pid, uid, "阿念", "{}", "{}", json.dumps(SPEC, ensure_ascii=False), "diary", "{}", "active", "care", t, t),
        )

    # ── 2. 发送含关键背景的消息 → 事实落库 ───────────────────
    print("\n=== 2. 落库与跨会话 ===")
    c1 = client.post(f"/api/personas/{pid}/conversations", json={}, headers=H).json()["id"]
    sent = client.post(f"/api/conversations/{c1}/messages", json={"content": "我妈下周要做手术，我有点慌"}, headers=H)
    check(sent.status_code == 200, "非流式发送成功", f"status={sent.status_code}")
    facts = client.get(f"/api/personas/{pid}/memories", headers=H).json()["items"]
    check(len(facts) == 1 and facts[0]["fact"] == "我妈下周要做手术", "关键背景已记为事实卡", str(facts))

    with db_session() as conn:
        clause = memory_clause(conn, pid)
    check("我妈下周要做手术" in clause, "事实注入 system_prompt 片段")

    # 跨会话：新会话发送后，旧事实仍在（不随 20 条窗口丢失）
    c2 = client.post(f"/api/personas/{pid}/conversations", json={}, headers=H).json()["id"]
    client.post(f"/api/conversations/{c2}/messages", json={"content": "今天天气不错"}, headers=H)
    with db_session() as conn:
        clause2 = memory_clause(conn, pid)
    check("我妈下周要做手术" in clause2, "跨会话记忆保留")

    # ── 3. 删除生效 ───────────────────────────────────────────
    print("\n=== 3. 删除 ===")
    fid = facts[0]["id"]
    d = client.delete(f"/api/personas/{pid}/memories/{fid}", headers=H)
    check(d.status_code == 204, "删除事实卡 204")
    with db_session() as conn:
        check("我妈下周要做手术" not in memory_clause(conn, pid), "删除后立即从 system_prompt 消失")
    d2 = client.delete(f"/api/personas/{pid}/memories/{fid}", headers=H)
    check(d2.status_code == 404, "重复删除 404")

    # ── 4. 上限 10 条 + 幂等去重 ──────────────────────────────
    print("\n=== 4. 上限与去重 ===")
    with db_session() as conn:
        for i in range(15):
            record_fact(conn, pid, f"事项{i}下周要做检查")
        again = record_fact(conn, pid, "事项14下周要做检查")  # 最后插入的，必定保留
        rows = conn.execute("SELECT fact FROM persona_memories WHERE persona_id=?", (pid,)).fetchall()
    check(len(rows) == MAX_FACTS, f"最多保留 {MAX_FACTS} 条", f"实际={len(rows)}")
    check(again is False, "重复事实不新增")

    # ── 5. 不占配额 ───────────────────────────────────────────
    print("\n=== 5. 配额 ===")
    with db_session() as conn:
        u = conn.execute("SELECT quota_chat_used FROM users WHERE id=?", (uid,)).fetchone()
        used = u["quota_chat_used"]
    # 刚才两条 chat：一条非流式 + 一条流式，各扣 1；记忆提取本身不额外扣
    check(used == 2, "记忆提取不额外扣配额", f"chat_used={used}")

print(f"\n=== 结果: {passed} passed, {failed} failed ===")
sys.exit(1 if failed else 0)
