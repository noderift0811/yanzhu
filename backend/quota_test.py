"""Concurrent quota consumption must never exceed a user's daily limit."""
from __future__ import annotations

import os
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor

_tmp = tempfile.mkdtemp(prefix="yz-quota-")
os.environ["DB_PATH"] = os.path.join(_tmp, "test.db")

from app.quota import consume_quota  # noqa: E402
from app.errors import ApiError  # noqa: E402
from app.localtime import user_today_str  # noqa: E402

db_path = os.environ["DB_PATH"]
conn = sqlite3.connect(db_path)
conn.execute(
    """CREATE TABLE users (
        id TEXT PRIMARY KEY,
        quota_gen_daily INTEGER NOT NULL,
        quota_chat_daily INTEGER NOT NULL,
        quota_gen_used INTEGER NOT NULL,
        quota_chat_used INTEGER NOT NULL,
        quota_reset_at TEXT NOT NULL
    )"""
)
conn.execute(
    "INSERT INTO users VALUES (?, ?, ?, ?, ?, ?)",
    ("test-user", 10, 17, 0, 0, user_today_str()),
)
conn.commit()
conn.close()


def consume_one() -> str:
    conn = sqlite3.connect(db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        consume_quota(conn, "test-user", "chat")
        conn.commit()
        return "consumed"
    except ApiError as e:
        conn.rollback()
        if e.status == 429:
            return "limited"
        raise
    finally:
        conn.close()


with ThreadPoolExecutor(max_workers=24) as pool:
    outcomes = list(pool.map(lambda _: consume_one(), range(48)))

check = sqlite3.connect(db_path)
used = check.execute("SELECT quota_chat_used FROM users WHERE id='test-user'").fetchone()[0]
check.close()
assert outcomes.count("consumed") == 17, outcomes.count("consumed")
assert outcomes.count("limited") == 31, outcomes.count("limited")
assert used == 17, used
print("[PASS] concurrent quota consumption is capped at the daily limit")
