"""统一自然日口径（B3）。

问题：三套实现分裂——quota 用服务器本地 date.today()、pets 用 UTC 日期、
scenes 用 UTC 绝对时刻。东八区用户 00:00–08:00 打卡会被记成"昨天"，
而配额已按本地日期刷新，出现"配额刷新了、火花没刷新"的割裂。

方案：所有"自然日"判定走本模块的 user_today()，时区由请求头 X-TZ-Offset
（UTC 偏移分钟数，东八区=480）决定，缺省 480。scenes 的冷却是绝对时间差，
不是自然日，刻意留在 UTC —— 改成自然日反而破坏 30 天冷却的语义。

历史数据不需要迁移：last_checkin / pet_checkins.created_at 存的是完整 UTC
时间戳，可用 date_of_utc_ts() 精确反算用户本地日期，老用户的 streak 不回退。
"""
from __future__ import annotations

import contextvars
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

DEFAULT_TZ_OFFSET = 480  # Asia/Shanghai (UTC+8)
MIN_OFFSET, MAX_OFFSET = -720, 840  # UTC-12 .. UTC+14
TZ_HEADER = "X-TZ-Offset"

_tz_offset: contextvars.ContextVar[int] = contextvars.ContextVar(
    "yz_tz_offset", default=DEFAULT_TZ_OFFSET
)


def parse_tz_offset(raw: Optional[str]) -> int:
    """解析请求头；缺失/非法/超范围一律回落默认，绝不因头脏了让业务 500。"""
    if raw is None or str(raw).strip() == "":
        return DEFAULT_TZ_OFFSET
    try:
        minutes = int(str(raw).strip())
    except (TypeError, ValueError):
        return DEFAULT_TZ_OFFSET
    return max(MIN_OFFSET, min(MAX_OFFSET, minutes))


def set_tz_offset(minutes: Any):
    """返回 ContextVar token，配合 reset_tz_offset 在请求结束时还原。"""
    return _tz_offset.set(parse_tz_offset(minutes))


def reset_tz_offset(token) -> None:
    _tz_offset.reset(token)


def current_offset() -> int:
    return _tz_offset.get()


def user_today(offset: Optional[int] = None) -> date:
    minutes = current_offset() if offset is None else parse_tz_offset(offset)
    return datetime.now(timezone(timedelta(minutes=minutes))).date()


def user_today_str(offset: Optional[int] = None) -> str:
    return user_today(offset).isoformat()


def date_of_utc_ts(ts: Optional[str], offset: Optional[int] = None) -> Optional[date]:
    """把完整 UTC 时间戳转成用户本地日期。

    last_checkin / pet_checkins.created_at 存的是带 +00:00 的完整时刻，
    反算后 00:30 / 07:59 / 08:01（北京时间）都落在同一自然日。
    纯 YYYY-MM-DD 也兼容（当作 UTC 零点，转 +8 后日期不变）。
    """
    if not ts:
        return None
    minutes = current_offset() if offset is None else parse_tz_offset(offset)
    try:
        dt = datetime.fromisoformat(str(ts).strip())
    except ValueError:
        try:
            return date.fromisoformat(str(ts)[:10])
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone(timedelta(minutes=minutes))).date()
