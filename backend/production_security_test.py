"""生产部署安全配置验收：不启动 HTTP 服务、不依赖数据库。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from starlette.requests import Request

from app.config import Settings, validate_production_settings
from app.ratelimit import client_ip


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {label}" + (f" -> {detail}" if detail else ""))
    if not ok:
        raise SystemExit(1)


production = Settings(
    app_env="production",
    jwt_secret="a"*32,
    cors_origins="https://example.com",
    allowed_hosts="example.com",
    trusted_proxy_ips="127.0.0.1",
    demo_user_enabled=False,
    rate_limit_disabled=False,
)
check("生产配置通过", validate_production_settings(production) == [])

weak = production.model_copy(update={"jwt_secret": "change-me"})
check("弱 JWT 被拒绝", "JWT_SECRET" in " ".join(validate_production_settings(weak)))

wildcard_cors = production.model_copy(update={"cors_origins": "*"})
check("通配 CORS 被拒绝", any("CORS" in e for e in validate_production_settings(wildcard_cors)))

demo_on = production.model_copy(update={"demo_user_enabled": True})
check("生产演示账号被拒绝", any("DEMO" in e for e in validate_production_settings(demo_on)))

rate_off = production.model_copy(update={"rate_limit_disabled": True})
check("生产限流关闭被拒绝", any("RATE_LIMIT" in e for e in validate_production_settings(rate_off)))

framework = Settings(app_env="framework")
check("框架期配置不阻断启动", validate_production_settings(framework) == [])
check("框架期默认 CORS 通配", framework.cors_origin_list() == ["*"])

# Request 代理头只在 peer 来自可信代理时采用；不能让任意客户端伪造限流 IP。
def make_request(peer: str, forwarded: str) -> Request:
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "headers": [(b"x-forwarded-for", forwarded.encode())],
        "client": (peer, 12345),
        "server": ("localhost", 8100),
    }
    return Request(scope)

# 当前进程环境的框架期 trusted_proxy_ips 若不是精确代理配置，纯函数测试仅验证默认行为。
from app import ratelimit

class SettingsView:
    def trusted_proxy_list(self):
        return ["127.0.0.1"]

original = ratelimit.get_settings
ratelimit.get_settings = lambda: SettingsView()
check("可信代理可解析 X-Forwarded-For", client_ip(make_request("127.0.0.1", "203.0.113.10, 10.0.0.2")) == "203.0.113.10")
check("不可信代理忽略伪造头", client_ip(make_request("198.51.100.20", "203.0.113.10")) == "198.51.100.20")
ratelimit.get_settings = original

print("\nPRODUCTION_SECURITY_PASS")
