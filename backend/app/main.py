from __future__ import annotations

from contextlib import asynccontextmanager

import sqlite3

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import get_settings, validate_production_settings
from .db import connect
from .demo import ensure_demo_user
from .errors import install_error_handlers
from .localtime import TZ_HEADER, parse_tz_offset, reset_tz_offset, set_tz_offset
from .llm.openai_compat import close_http_client
from .models import init_db
from .pipeline.knowledge import validate_knowledge
from .pipeline.presets import validate_presets
from .routers import agent, auth, chat, codegen, corpus, decorate, imports, memory, meta, personas, pets


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    security_errors = validate_production_settings(settings)
    if security_errors:
        raise RuntimeError("生产部署安全配置无效: " + "；".join(security_errors))
    init_db()
    # 演示账号幂等播种：空库首启就存在，评委不必先注册（注册有 IP 限流）
    ensure_demo_user()
    # 场景预设与语料是数据表，写错（字段缺失 / 标签互斥冲突 / 某场景缺语料）
    # 会静默生成互相打架的限定词或检索不到证据，与骨架预设同理，启动期就红。
    errors = validate_presets() + validate_knowledge()
    if errors:
        raise RuntimeError("场景自检失败: " + "; ".join(errors))
    try:
        yield
    finally:
        await close_http_client()


def create_app() -> FastAPI:
    app = FastAPI(title="言筑 YanZhu API — by 未命名者", version="0.2.0", lifespan=lifespan)
    settings = get_settings()
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=settings.allowed_host_list(),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list(),
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Yanzhu-Token", "X-TZ-Offset", "Authorization"],
        allow_credentials=True,
    )
    install_error_handlers(app)

    @app.middleware("http")
    async def bind_user_timezone(request, call_next):
        # 每个请求按 X-TZ-Offset 绑定自然日时区，缺省 UTC+8。
        # 用 token 还原，避免并发请求间串时区（ContextVar 是任务隔离的）。
        token = set_tz_offset(request.headers.get(TZ_HEADER))
        try:
            return await call_next(request)
        finally:
            reset_tz_offset(token)
    for r in (auth.router, personas.router, agent.router, codegen.router, chat.router, meta.router, decorate.router, pets.router, memory.router, imports.router, corpus.router):
        app.include_router(r, prefix="/api")

    @app.get("/api/health")
    def health() -> dict:
        conn = connect()
        try:
            conn.execute("SELECT 1").fetchone()
        except sqlite3.Error as e:
            raise HTTPException(status_code=503, detail="database unavailable") from e
        finally:
            conn.close()
        return {"status": "ok", "app_env": get_settings().app_env}

    return app


app = create_app()
