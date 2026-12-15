from __future__ import annotations

import sqlite3
from contextlib import contextmanager

from .config import get_settings


def connect() -> sqlite3.Connection:
    settings = get_settings()
    settings.db_file.parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False：请求级短连接，允许依赖线程池与事件循环线程交接使用
    conn = sqlite3.connect(str(settings.db_file), timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=15000")
    return conn


@contextmanager
def db_session():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_db():
    """FastAPI 依赖：提交成功请求的事务。

    普通路由用 Depends(get_db, scope="function")，确保响应发出前完成提交；
    需要在流式响应期间持有连接的路由保留默认 request scope。
    """
    with db_session() as conn:
        yield conn
