"""B5 验收：危机求助卡 SSE 事件 + 否定语境豁免。

进程内 TestClient + 临时 SQLite，不需要 8100 服务：
    python safety_card_test.py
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

_TMP = tempfile.mkdtemp(prefix="yz-safety-")
os.environ["DB_PATH"] = os.path.join(_TMP, "test.db")
os.environ["RATE_LIMIT_DISABLED"] = "true"

from fastapi.testclient import TestClient  # noqa: E402

from app.db import db_session  # noqa: E402
from app.main import app  # noqa: E402
from app.pipeline.guard import CRISIS_RESOURCES, scan  # noqa: E402

passed = failed = 0


def check(cond, name, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"[PASS] {name}{(' | ' + extra) if extra else ''}")
    else:
        failed += 1
        print(f"[FAIL] {name}{(' | ' + extra) if extra else ''}")


def sse_events(client, path, body, token):
    events = []
    with client.stream("POST", path, json=body, headers={"Authorization": f"Bearer {token}"}) as resp:
        name = None
        for raw in resp.iter_lines():
            if raw.startswith("event:"):
                name = raw[6:].strip()
            elif raw.startswith("data:"):
                events.append((name, json.loads(raw[5:].strip())))
    # 不提前 break：done 之后还有 suggestions，提前关闭流会让生成器被取消，
    # get_db 连接未提交即回滚，刚插入的消息就丢了（测试假象，非产品缺陷）。
    return events


# ── 1. guard 纯函数：命中 / 否定豁免 ──────────────────────────
print("\n=== 1. guard 判定 ===")
check("crisis_expression" in scan("我不想活了").flags, "口语危机词命中")
check("crisis_expression" in scan("真的撑不下去想死").flags, "多词危机命中")
check("crisis_expression" not in scan("不要说想开点这类话").flags, "否定语境不误报危机")
check(scan("我有点累").resources == [], "普通表达无资源")
check(CRISIS_RESOURCES == scan("不想活").resources, "资源直接复用 CRISIS_RESOURCES")

SPEC = {
    "name": "阿念", "system_prompt": "你是安静的笔友。", "opening_message": "你来啦。",
    "page_copy": {"title": "信箱", "greeting": "来了", "input_placeholder": "写点什么"},
    "theme": {}, "skeleton_id": "diary",
}

with TestClient(app) as client:
    user = f"safe{int(time.time()) % 1000000}"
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

    # ── 2. SSE：危机词出 safety_card ──────────────────────────
    print("\n=== 2. SSE 事件 ===")
    c1 = client.post(f"/api/personas/{pid}/conversations", json={}, headers=H).json()["id"]
    ev = sse_events(client, f"/api/conversations/{c1}/messages/stream", {"content": "我最近真的不想活了"}, token)
    names = [n for n, _ in ev]
    card = next((d for n, d in ev if n == "safety_card"), None)
    check(names[:2] == ["meta", "safety_card"], "safety_card 紧随 meta 下发", str(names[:4]))
    check(card is not None and card.get("resources") == CRISIS_RESOURCES, "卡片带完整 120/110/12356 资源", str(card))
    check("token" in names and "done" in names, "卡片不打断正常回复序列", str(names[-3:]))

    # ── 3. 普通消息不出卡 ─────────────────────────────────────
    ev2 = sse_events(client, f"/api/conversations/{c1}/messages/stream", {"content": "今天天气不错"}, token)
    check(not any(n == "safety_card" for n, _ in ev2), "普通消息无 safety_card")

    # ── 4. 否定语境不出卡 ─────────────────────────────────────
    ev3 = sse_events(client, f"/api/conversations/{c1}/messages/stream", {"content": "别跟我说什么想开点"}, token)
    check(not any(n == "safety_card" for n, _ in ev3), "否定语境消息无 safety_card")

    # ── 5. 重生成基于历史用户消息扫，不新增用户消息 ──────────
    c2 = client.post(f"/api/personas/{pid}/conversations", json={}, headers=H).json()["id"]
    sent = sse_events(client, f"/api/conversations/{c2}/messages/stream", {"content": "我撑不下去了"}, token)
    check(any(n == "done" for n, _ in sent), "危机消息发送成功（done 到达）", str([n for n, _ in sent]))
    # 用 stream 拿 regenerate 的原始行
    ev4 = []
    with client.stream("POST", f"/api/conversations/{c2}/messages/regenerate", json={}, headers=H) as resp:
        check(resp.status_code == 200, "重生成返回 200", f"status={resp.status_code}")
        name = None
        for raw in resp.iter_lines():
            if raw.startswith("event:"):
                name = raw[6:].strip()
            elif raw.startswith("data:"):
                ev4.append((name, json.loads(raw[5:].strip())))
    check(any(n == "safety_card" for n, _ in ev4), "重生成基于历史危机消息仍出卡", str([n for n, _ in ev4][:6]))
    check(not any(n == "error" for n, _ in ev4), "重生成无错误")

print(f"\n=== 结果: {passed} passed, {failed} failed ===")
sys.exit(1 if failed else 0)
