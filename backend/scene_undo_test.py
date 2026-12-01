"""场景 24h 反悔 + 近 7 天用量统计验收（不破坏 demo 豁免与 30 天冷却）。"""
from __future__ import annotations

import os
import sys
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient  # noqa: E402

TMP = tempfile.TemporaryDirectory()
os.environ["DB_PATH"] = str(Path(TMP.name) / "undo-test.db")
os.environ["RATE_LIMIT_DISABLED"] = "true"

from app.main import app  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import db_session  # noqa: E402

PASS = 0
FAIL = 0


def check(label, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  PASS", label)
    else:
        FAIL += 1
        print("  FAIL", label, detail)


def reg(c, name):
    r = c.post("/api/auth/register", json={"username": name, "password": "testpass123"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def main():
    with TestClient(app) as c:
        h = reg(c, "undo" + uuid.uuid4().hex[:6])

        # 首次选 care
        check("选 care", c.post("/api/auth/scene", json={"scene": "care"}, headers=h).status_code == 200)
        me = c.get("/api/auth/me", headers=h).json()
        check("无反悔窗口", me["can_undo"] is False, me)

        # 造一个人格，再切到 study（冷却期内普通账号会被 409，直接改库模拟已过冷却）
        r = c.post("/api/personas", json={"tags": ["倾听"], "free_text": "陪我聊天"}, headers=h)
        check("造人格", r.status_code == 201, r.text)
        pid = r.json()["id"]

        with db_session() as conn:
            conn.execute(
                "UPDATE users SET scene_changed_at=? WHERE username LIKE 'undo%'",
                ((datetime.now(timezone.utc) - timedelta(days=31)).isoformat(timespec="seconds"),),
            )
        r = c.post("/api/auth/scene", json={"scene": "study", "confirm": True}, headers=h)
        check("切到 study", r.status_code == 200 and r.json()["scene_id"] == "study", r.text)
        check("归档 1 个人格", r.json().get("archived_personas") == 1, r.text)

        me = c.get("/api/auth/me", headers=h).json()
        check("24h 反悔可用", me["can_undo"] is True, me)
        check("反悔来源为 care", me["undo_from"] == "care", me)
        check("冷却仍在（不能借反悔绕过）", me["can_switch"] is False, me)

        archived = c.get("/api/personas?scope=archived", headers=h).json()
        check("人格已归档", len(archived["items"]) == 1, archived)

        # 反悔
        u = c.post("/api/auth/scene/undo", headers=h)
        check("反悔成功", u.status_code == 200 and u.json().get("undone") is True, u.text)
        check("回到 care", u.json()["scene_id"] == "care", u.json())
        check("恢复 1 个人格", u.json()["restored_personas"] == 1, u.json())
        active = c.get("/api/personas?scope=active", headers=h).json()
        check("人格回到当前场景", any(x["id"] == pid for x in active["items"]), active)

        me = c.get("/api/auth/me", headers=h).json()
        check("反悔只能一次", me["can_undo"] is False, me)
        u2 = c.post("/api/auth/scene/undo", headers=h)
        check("二次反悔被拒", u2.status_code == 409 and u2.json()["code"] == "UNDO_EXPIRED", u2.text)

        # demo 账号：豁免不动，反悔接口关闭
        demo = {"Authorization": ""}
        r = c.post("/api/auth/login", json={"username": get_settings().demo_username, "password": get_settings().demo_password})
        check("演示账号登录", r.status_code == 200, r.text)
        demo = {"Authorization": f"Bearer {r.json()['access_token']}"}
        dme = c.get("/api/auth/me", headers=demo).json()
        check("demo 仍可随时切换", dme["can_switch"] is True and dme["is_demo"] is True, dme)
        check("demo 不显示反悔", dme["can_undo"] is False, dme)
        du = c.post("/api/auth/scene/undo", headers=demo)
        check("demo 反悔被拒", du.status_code == 409 and du.json()["code"] == "UNDO_DEMO", du.text)

        # 近 7 天统计：新增的同用户 llm_calls 在当天桶里
        with db_session() as conn:
            uid = conn.execute("SELECT id FROM users WHERE username LIKE 'undo%' LIMIT 1").fetchone()["id"]
            today = datetime.now(timezone.utc).isoformat(timespec="seconds")
            old = (datetime.now(timezone.utc) - timedelta(days=9)).isoformat(timespec="seconds")
            for purpose, when, status in (
                ("engineer", today, "ok"), ("persona", today, "ok"),
                ("persona", today, "error"), ("engineer", old, "ok"),
            ):
                conn.execute(
                    "INSERT INTO llm_calls (user_id, purpose, adapter, model, latency_ms, status, created_at)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (uid, purpose, "mock", "mock", 0, status, when),
                )
        us = c.get("/api/auth/usage", headers=h).json()
        check("近 7 天恰好 7 桶", len(us["days"]) == 7, us)
        # 造人格时有 1 次真实 engineer 调用（Mock 也记日志），所以 engineer ok 基线为 1+1
        check("统计合计 4（排除 9 天前）", us["total"] == 4, us)
        today_bucket = us["days"][-1]["purposes"]
        check("engineer 成功 2（含造人格）", today_bucket.get("engineer", {}).get("ok") == 2, today_bucket)
        check("persona 成功 1 + 失败 1", today_bucket.get("persona") == {"ok": 1, "error": 1}, today_bucket)
        check("日期升序", us["days"][0]["date"] < us["days"][-1]["date"], us["days"])

    print(f"\nRESULT {PASS} pass / {FAIL} fail")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
