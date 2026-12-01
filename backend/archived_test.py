"""B2 验收：归档人格可回溯 + 只读守卫。

用进程内 TestClient + 临时 SQLite，不需要启动 8100 服务：
    python archived_test.py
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

# 必须在导入 app 之前设置：get_settings() 带 lru_cache，导入即固定 DB 路径
_TMP = tempfile.mkdtemp(prefix="yz-archived-")
os.environ["DB_PATH"] = os.path.join(_TMP, "test.db")
os.environ["RATE_LIMIT_DISABLED"] = "true"

from fastapi.testclient import TestClient  # noqa: E402

from app.db import db_session  # noqa: E402
from app.main import app  # noqa: E402

passed = failed = 0


def check(cond, name, extra=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"[PASS] {name}{(' | ' + extra) if extra else ''}")
    else:
        failed += 1
        print(f"[FAIL] {name}{(' | ' + extra) if extra else ''}")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


SPEC = {
    "name": "阿念",
    "system_prompt": "你是阿念，一位安静的笔友。",
    "opening_message": "你来啦，我泡了茶。",
    "page_copy": {"title": "阿念的信箱", "greeting": "来了", "input_placeholder": "写点什么"},
    "theme": {},
    "skeleton_id": "diary",
}


with TestClient(app) as client:
    user = f"arch{int(time.time()) % 1000000}"
    reg = client.post("/api/auth/register", json={"username": user, "password": "test123456"})
    check(reg.status_code == 201, "注册测试账号", f"status={reg.status_code}")
    token = reg.json()["access_token"]
    H = {"Authorization": f"Bearer {token}"}
    uid = client.get("/api/auth/me", headers=H).json()["id"]
    sc = client.post("/api/auth/scene", json={"scene": "care"}, headers=H)
    check(sc.status_code == 200, "选定场景", f"status={sc.status_code}")

    pid, cid = str(uuid.uuid4()), str(uuid.uuid4())
    with db_session() as conn:
        t = now()
        conn.execute(
            "INSERT INTO personas (id,user_id,name,keywords_json,brief_json,spec_json,skeleton_id,"
            " theme_json,status,scene_id,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (pid, uid, "阿念", json.dumps({"tags": ["温柔"], "free_text": ""}, ensure_ascii=False),
             "{}", json.dumps(SPEC, ensure_ascii=False), "diary", "{}", "active", "care", t, t),
        )
        conn.execute(
            "INSERT INTO conversations (id,persona_id,user_id,title,created_at,updated_at) VALUES (?,?,?,?,?,?)",
            (cid, pid, uid, "聊聊近况", t, t),
        )
        conn.execute(
            "INSERT INTO messages (conversation_id,role,content,tokens,created_at) VALUES (?,?,?,?,?)",
            (cid, "assistant", "你来啦，我泡了茶。", 0, t),
        )
        conn.execute(
            "INSERT INTO messages (conversation_id,role,content,tokens,created_at) VALUES (?,?,?,?,?)",
            (cid, "user", "我妈下周要做手术", 0, t),
        )

    # ── 1. 列表与计数 ────────────────────────────────────────
    active = client.get("/api/personas", headers=H)
    body = active.json()
    check(active.status_code == 200 and len(body["items"]) == 1, "默认 scope=active 只回活跃人格")
    check(body.get("scope") == "active" and body.get("active_count") == 1
          and body.get("archived_count") == 0, "回传 scope 与两种计数", json.dumps({k: body.get(k) for k in ("scope", "active_count", "archived_count")}, ensure_ascii=False))
    bad = client.get("/api/personas?scope=nope", headers=H)
    check(bad.status_code == 400 and bad.json().get("code") == "INVALID_SCOPE", "非法 scope 返回 400")

    # 模拟「切换场景」把人格归档（真实路径见 scenes.py，这里只验证读侧行为）
    with db_session() as conn:
        conn.execute("UPDATE personas SET status='archived' WHERE id=?", (pid,))

    listing = client.get("/api/personas", headers=H).json()
    check(len(listing["items"]) == 0 and listing["archived_count"] == 1, "归档后活跃列表为空、归档计数为 1")
    arch = client.get("/api/personas?scope=archived", headers=H)
    arch_body = arch.json()
    check(arch.status_code == 200 and len(arch_body["items"]) == 1, "归档列表可读", f"items={len(arch_body.get('items', []))}")
    item = arch_body["items"][0]
    check(item["status"] == "archived" and item["scene_id"] == "care", "归档项带状态与来源场景")
    check(item.get("is_primary") is False, "归档项不会显示为主页面星标")
    check(arch_body["archived_count"] == len(arch_body["items"]), "Tab 条数等于 archived_count")
    check(all(k in item for k in ("name", "skeleton_name", "theme", "keywords")), "归档项复用卡片封面所需字段")

    # ── 2. 历史资产可读 ──────────────────────────────────────
    detail = client.get(f"/api/personas/{pid}", headers=H)
    check(detail.status_code == 200 and detail.json().get("spec", {}).get("opening_message"), "归档人格详情可读")
    convs = client.get(f"/api/personas/{pid}/conversations", headers=H)
    check(convs.status_code == 200 and len(convs.json()["items"]) == 1, "归档人格会话列表可读")
    msgs = client.get(f"/api/conversations/{cid}/messages", headers=H)
    check(msgs.status_code == 200 and len(msgs.json()["items"]) == 2, "归档会话历史消息可读（可导出）")

    # ── 3. 只读守卫：归档后不得再产生新内容 ───────────────────
    cases = [
        ("新建会话", client.post(f"/api/personas/{pid}/conversations", json={}, headers=H)),
        ("非流式发消息", client.post(f"/api/conversations/{cid}/messages", json={"content": "还在吗"}, headers=H)),
        ("流式发消息", client.post(f"/api/conversations/{cid}/messages/stream", json={"content": "还在吗"}, headers=H)),
        ("重生成回复", client.post(f"/api/conversations/{cid}/messages/regenerate", json={}, headers=H)),
        ("改名/换骨架", client.patch(f"/api/personas/{pid}", json={"name": "新名字"}, headers=H)),
        ("重新生成人格", client.post(f"/api/personas/{pid}/regenerate", json={"tags": ["毒舌"], "free_text": ""}, headers=H)),
    ]
    for label, resp in cases:
        check(resp.status_code == 409 and resp.json().get("code") == "PERSONA_ARCHIVED",
              f"归档后禁止：{label}", f"status={resp.status_code} code={resp.json().get('code')}")

    # 删除属于清理，仍应放行（用户有权删掉自己的历史资产）
    deleted = client.delete(f"/api/personas/{pid}", headers=H)
    check(deleted.status_code == 204, "归档人格仍可删除")
    after = client.get("/api/personas?scope=archived", headers=H).json()
    check(after["archived_count"] == 0 and after["items"] == [], "删除后归档列表同步归零")

print(f"\nRESULT: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
