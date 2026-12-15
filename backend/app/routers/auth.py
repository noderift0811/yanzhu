from __future__ import annotations

import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Depends, Request

from ..config import get_settings
from ..db import get_db
from ..deps import get_current_user
from ..errors import ApiError
from ..ratelimit import LOGIN_LIMIT, REGISTER_LIMIT, check_limit_if_enabled
from ..scenes import choose_scene, ensure_primary_persona, scene_profile, tone_of, undo_scene, update_tone
from ..schemas import LoginIn, RefreshIn, RegisterIn, SceneIn, TokenOut, ToneIn
from ..security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _issue_tokens(conn: sqlite3.Connection, user_id: str) -> TokenOut:
    access = create_access_token(user_id)
    refresh, jti = create_refresh_token(user_id)
    s = get_settings()
    expires = datetime.now(timezone.utc) + timedelta(days=s.jwt_refresh_ttl_days)
    conn.execute(
        "INSERT INTO refresh_tokens (jti, user_id, expires_at, created_at) VALUES (?,?,?,?)",
        (jti, user_id, expires.isoformat(timespec="seconds"), _utcnow()),
    )
    return TokenOut(access_token=access, refresh_token=refresh)


@router.post("/register", response_model=TokenOut, status_code=201)
def register(
    body: RegisterIn,
    request: Request,
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> TokenOut:
    check_limit_if_enabled(request, *REGISTER_LIMIT, scope="register")
    exists = conn.execute("SELECT 1 FROM users WHERE username=?", (body.username,)).fetchone()
    if exists:
        raise ApiError(409, "USERNAME_TAKEN", "用户名已被注册")
    uid = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO users (id, username, password_hash, quota_reset_at, created_at) VALUES (?,?,?,?,?)",
        (uid, body.username, hash_password(body.password), date.today().isoformat(), _utcnow()),
    )
    return _issue_tokens(conn, uid)


@router.post("/login", response_model=TokenOut)
async def login(
    body: LoginIn,
    request: Request,
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> TokenOut:
    check_limit_if_enabled(request, *LOGIN_LIMIT, scope="login")
    row = conn.execute("SELECT * FROM users WHERE username=?", (body.username,)).fetchone()
    if row is None or not await verify_password(body.password, row["password_hash"]):
        raise ApiError(401, "INVALID_CREDENTIALS", "用户名或密码错误")
    return _issue_tokens(conn, row["id"])


@router.post("/refresh", response_model=TokenOut)
def refresh(
    body: RefreshIn,
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> TokenOut:
    try:
        payload = decode_token(body.refresh_token)
    except jwt.PyJWTError:
        raise ApiError(401, "INVALID_REFRESH", "刷新令牌无效或已过期")
    if payload.get("type") != "refresh":
        raise ApiError(401, "INVALID_REFRESH", "刷新令牌类型错误")
    row = conn.execute("SELECT * FROM refresh_tokens WHERE jti=?", (payload.get("jti"),)).fetchone()
    if row is None:
        raise ApiError(401, "INVALID_REFRESH", "刷新令牌已吊销（可能已轮换），请重新登录")
    # 轮换：旧 jti 作废，顺带清理过期令牌
    conn.execute("DELETE FROM refresh_tokens WHERE expires_at < ?", (_utcnow(),))
    conn.execute("DELETE FROM refresh_tokens WHERE jti=?", (row["jti"],))
    return _issue_tokens(conn, row["user_id"])


@router.get("/me")
def me(
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> dict:
    return {
        "id": user["id"],
        "username": user["username"],
        "quota_gen_daily": user["quota_gen_daily"],
        "quota_chat_daily": user["quota_chat_daily"],
        "quota_gen_used": user["quota_gen_used"],
        "quota_chat_used": user["quota_chat_used"],
        "quota_reset_at": user["quota_reset_at"],
        "created_at": user["created_at"],
        # 场景与语气：前端据此决定是否强制进引导页、悬浮球显示什么状态
        **scene_profile(user, conn),
        "tone": tone_of(user),
        # 登录落点：有主页面则直接进 /chat/:id，否则进开站页
        "primary_persona_id": ensure_primary_persona(conn, user),
    }


@router.post("/scene")
def set_scene(
    body: SceneIn,
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> dict:
    """首次选场景或受控切换。规则全在 scenes.py，路由只做透传。"""
    return choose_scene(conn, user, body.scene, body.confirm)


@router.get("/usage")
def usage(
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> dict:
    """近 7 天 LLM 调用统计：按用户自然日聚合，按用途分列。

    口径：llm_calls.created_at 是完整 UTC 时间戳，用 date_of_utc_ts 反算本地日期，
    与配额/宠物的自然日一致；只统计该账号，含失败调用（status 区分）。
    """
    from datetime import timedelta

    from ..localtime import date_of_utc_ts, user_today

    today = user_today()
    days = [(today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    buckets = {d: {} for d in days}
    rows = conn.execute(
        "SELECT purpose, status, created_at FROM llm_calls WHERE user_id=? AND created_at>=?",
        (user["id"], (today - timedelta(days=7)).isoformat()),
    ).fetchall()
    for r in rows:
        d = date_of_utc_ts(r["created_at"])
        if not d or d.isoformat() not in buckets:
            continue
        b = buckets[d.isoformat()]
        slot = b.setdefault(r["purpose"], {"ok": 0, "error": 0})
        slot[r["status"] if r["status"] in ("ok", "error") else "error"] += 1
    return {
        "days": [{"date": d, "purposes": buckets[d]} for d in days],
        "total": sum(sum(v["ok"] + v["error"] for v in b.values()) for b in buckets.values()),
    }


@router.post("/scene/undo")
def undo_switch(
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> dict:
    """24h 内反悔一次场景切换；demo 账号拒绝（它本就能随时连切）。"""
    return undo_scene(conn, user)


@router.patch("/tone")
def set_tone(
    body: ToneIn,
    user: sqlite3.Row = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db, scope="function"),
) -> dict:
    """语气开关：只改传了的项，不调 LLM、不耗生成配额。"""
    tone = update_tone(conn, user, body.model_dump(exclude_none=True))
    return {"tone": tone}
