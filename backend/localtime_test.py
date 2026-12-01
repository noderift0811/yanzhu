"""B3 验收：自然日口径归一。

用进程内 TestClient + 临时 SQLite，不需要启动 8100 服务：
    python localtime_test.py

覆盖：
1. 纯函数：三个时点（北京 00:30/07:59/08:01）在 UTC 口径下分属两天，
   按 +8 反算后归到同一自然日；跨时区偏移落在不同的本地日。
2. ContextVar：middleware 按 X-TZ-Offset 绑定，脏值回落 +8。
3. 端到端：checkin 按本地自然日去重（老 UTC 口径会误判的三点全部识别为今天）。
4. 配额：check_quota 与宠物同一自然日，跨日重置为本地日期。
5. 老数据：last_checkin 为 UTC 时间戳时 streak 不回退；日历从 created_at 反算归位。
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import time
import uuid
from datetime import date, datetime, time as dtime, timedelta, timezone

_TMP = tempfile.mkdtemp(prefix="yz-localtime-")
os.environ["DB_PATH"] = os.path.join(_TMP, "test.db")
os.environ["RATE_LIMIT_DISABLED"] = "true"

from fastapi.testclient import TestClient  # noqa: E402

from app.db import db_session  # noqa: E402
from app.localtime import (  # noqa: E402
    DEFAULT_TZ_OFFSET,
    date_of_utc_ts,
    parse_tz_offset,
    reset_tz_offset,
    set_tz_offset,
    user_today,
)
from app.main import app  # noqa: E402
from app.quota import check_quota  # noqa: E402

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


def local_to_utc(day: date, hhmm: dtime, offset_min: int = 480) -> str:
    """把某本地时区的时刻写成 UTC ISO 时间戳（模拟 DB 里的存储格式）。"""
    tz = timezone(timedelta(minutes=offset_min))
    return datetime.combine(day, hhmm, tzinfo=tz).astimezone(timezone.utc).isoformat(timespec="seconds")


SPEC = {
    "name": "团子",
    "system_prompt": "你是安静的笔友。",
    "opening_message": "你来啦。",
    "page_copy": {"title": "信箱", "greeting": "来了", "input_placeholder": "写点什么"},
    "theme": {},
    "skeleton_id": "diary",
}

# ── 1. 纯函数：三时点 + 跨时区 ──────────────────────────────
print("\n=== 1. 纯函数换算 ===")
D = date(2026, 12, 1)
t0030 = local_to_utc(D, dtime(0, 30))   # UTC 11-30 16:30
t0759 = local_to_utc(D, dtime(7, 59))   # UTC 11-30 23:59
t0801 = local_to_utc(D, dtime(8, 1))    # UTC 12-01 00:01
check(date.fromisoformat(t0030[:10]) == date(2026, 11, 30), "00:30 的 UTC 日期是前一天（旧口径会错位）", t0030)
check(date.fromisoformat(t0759[:10]) == date(2026, 11, 30), "07:59 的 UTC 日期是前一天（旧口径会错位）", t0759)
check(date.fromisoformat(t0801[:10]) == date(2026, 12, 1), "08:01 的 UTC 日期与本地同日", t0801)

tok = set_tz_offset(480)
try:
    check(date_of_utc_ts(t0030) == D, "00:30 按 +8 反算归到 12-01", str(date_of_utc_ts(t0030)))
    check(date_of_utc_ts(t0759) == D, "07:59 按 +8 反算归到 12-01", str(date_of_utc_ts(t0759)))
    check(date_of_utc_ts(t0801) == D, "08:01 按 +8 反算归到 12-01", str(date_of_utc_ts(t0801)))
    check(date_of_utc_ts(t0801, -300) == date(2026, 11, 30), "同一时刻按 UTC-5 落在 11-30（跨时区正确）")
finally:
    reset_tz_offset(tok)

check(parse_tz_offset(None) == DEFAULT_TZ_OFFSET, "缺失头回落默认 +8")
check(parse_tz_offset("abc") == DEFAULT_TZ_OFFSET, "非法头回落默认 +8")
check(parse_tz_offset("9999") == 840, "超范围头夹逼到 UTC+14")
check(parse_tz_offset("-480") == -480, "合法负偏移原样解析")

# ── 2. ContextVar 绑定 ───────────────────────────────────────
print("\n=== 2. ContextVar 绑定 ===")
tok = set_tz_offset(0)
check(user_today() == datetime.now(timezone.utc).date(), "set_tz_offset(0) 后今天=UTC 日")
reset_tz_offset(tok)
tok2 = set_tz_offset(480)
check(tok2 is not None and user_today() == datetime.now(timezone(timedelta(minutes=480))).date(),
      "set_tz_offset(480) 返回 token 且今天按 +8 算")
reset_tz_offset(tok2)

# ── 3/4/5. 端到端 ───────────────────────────────────────────
print("\n=== 3-5. 端到端 / 配额 / 老数据 ===")
with TestClient(app) as client:
    user = f"tz{int(time.time()) % 1000000}"
    reg = client.post("/api/auth/register", json={"username": user, "password": "test123456"})
    check(reg.status_code == 201, "注册测试账号", f"status={reg.status_code}")
    H = {"Authorization": f"Bearer {reg.json()['access_token']}", "X-TZ-Offset": "480"}
    uid = client.get("/api/auth/me", headers=H).json()["id"]
    client.post("/api/auth/scene", json={"scene": "care"}, headers=H)

    pid = str(uuid.uuid4())
    t = now()
    with db_session() as conn:
        conn.execute(
            "INSERT INTO personas (id,user_id,name,keywords_json,brief_json,spec_json,skeleton_id,"
            " theme_json,status,scene_id,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (pid, uid, "团子", json.dumps({"tags": ["温柔"], "free_text": ""}, ensure_ascii=False),
             "{}", json.dumps(SPEC, ensure_ascii=False), "diary", "{}", "active", "care", t, t),
        )

    # GET 幂等建宠物
    r = client.get(f"/api/personas/{pid}/pet", headers=H)
    check(r.status_code == 200 and r.json().get("streak") == 0, "首次读宠物 streak=0")

    # 三个时点：构造 last_checkin 为"本地今天 00:30/07:59/08:01"的 UTC 时间戳，
    # 按新口径都应识别为"今天已续"（checked_in=False）；旧 UTC 口径会把前两个算成昨天。
    local_today = user_today(480)
    for label, hhmm in (("00:30", dtime(0, 30)), ("07:59", dtime(7, 59)), ("08:01", dtime(8, 1))):
        ts = local_to_utc(local_today, hhmm)
        with db_session() as conn:
            conn.execute(
                "UPDATE pets SET last_checkin=?, streak=3, best_streak=3 WHERE persona_id=?", (ts, pid)
            )
        r = client.post(f"/api/personas/{pid}/pet/checkin", json={}, headers=H)
        body = r.json()
        check(r.status_code == 200 and body.get("checked_in") is False,
              f"{label} 打卡判定为今天已续，不再累加 streak", f"checked_in={body.get('checked_in')}")

    # 真·跨日：last_checkin 为本地昨天 23:00，今天打卡应 +1 且不召回
    yesterday_utc = local_to_utc(local_today - timedelta(days=1), dtime(23, 0))
    with db_session() as conn:
        conn.execute(
            "UPDATE pets SET last_checkin=?, streak=4, best_streak=4 WHERE persona_id=?", (yesterday_utc, pid)
        )
    r = client.post(f"/api/personas/{pid}/pet/checkin", json={}, headers=H)
    body = r.json()
    check(body.get("checked_in") is True and body.get("streak") == 5 and body.get("recalled") is False,
          "昨天续过→今天 streak 4→5，不误判断签", f"streak={body.get('streak')} recalled={body.get('recalled')}")

    # 老数据：last_checkin 是 UTC 口径下"昨天 23:59 UTC"= 本地今天 07:59，
    # 旧代码截前 10 位会认为是昨天而 streak+1；新代码反算成今天应去重（streak 不变）。
    legacy_utc = local_to_utc(local_today, dtime(7, 59))
    with db_session() as conn:
        conn.execute(
            "UPDATE pets SET last_checkin=?, streak=12, best_streak=12 WHERE persona_id=?", (legacy_utc, pid)
        )
    r = client.post(f"/api/personas/{pid}/pet/checkin", json={}, headers=H)
    body = r.json()
    check(body.get("checked_in") is False and body.get("streak") == 12,
          "老 UTC 时间戳 streak=12 不回退、不虚增", f"checked_in={body.get('checked_in')} streak={body.get('streak')}")

    # 日历反算：历史 checkin_date 存 UTC 日期(11-30)，created_at 是本地 00:30 的 UTC 时刻。
    # 新口径下这一格应落到本地今天(12-01)，而不是 checkin_date 写的 11-30。
    cdate = (local_today - timedelta(days=1)).isoformat()  # UTC 日期
    with db_session() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO pet_checkins (persona_id, checkin_date, created_at) VALUES (?,?,?)",
            (pid, cdate, local_to_utc(local_today, dtime(0, 30))),
        )
    cal = client.get(f"/api/personas/{pid}/pet", headers=H).json()["calendar"]
    today_cells = [c for c in cal if c["is_today"]]
    check(len(today_cells) == 1 and today_cells[0]["checked"] is True,
          "历史格子按 created_at 反算归到本地今天", f"today={today_cells[0] if today_cells else None}")

    # 配额：把 quota_reset_at 设为本地昨天、用量拉满，带 +8 头触发 check_quota 应重置为本地今天
    with db_session() as conn:
        conn.execute(
            "UPDATE users SET quota_chat_used=999, quota_reset_at=? WHERE id=?",
            ((local_today - timedelta(days=1)).isoformat(), uid),
        )
    with db_session() as conn:
        fresh = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        check_quota(conn, fresh, "chat")
        after = conn.execute("SELECT quota_chat_used, quota_reset_at FROM users WHERE id=?", (uid,)).fetchone()
    check(after["quota_reset_at"] == local_today.isoformat() and after["quota_chat_used"] == 0,
          "配额跨日重置为本地日期，与宠物同一自然日", f"reset_at={after['quota_reset_at']}")

    # 脏头不影响业务：非法 offset 回落 +8，接口仍 200
    bad = dict(H, **{"X-TZ-Offset": "not-a-number"})
    r = client.get(f"/api/personas/{pid}/pet", headers=bad)
    check(r.status_code == 200, "非法 X-TZ-Offset 头不导致 500")

print(f"\n=== 结果: {passed} passed, {failed} failed ===")
sys.exit(1 if failed else 0)
