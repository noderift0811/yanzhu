from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import model_validator

APP_ROOT = Path(__file__).resolve().parent.parent  # backend/


class Settings(BaseSettings):
    """双密钥分离：ENGINEER_LLM_* 管生成，PERSONA_LLM_* 管聊天；留空走 Mock。"""

    model_config = SettingsConfigDict(
        env_file=str(APP_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "framework"
    jwt_secret: str = "dev-secret-please-change-me-in-production-0123456789abcdef"
    jwt_access_ttl_min: int = 15
    jwt_refresh_ttl_days: int = 7
    db_path: str = "data/yanzhu.db"

    # 工程师 AI（强模型，产 spec JSON）
    engineer_llm_adapter: str = "deepseek"
    engineer_llm_base_url: str = "https://api.deepseek.com/v1"
    engineer_llm_api_key: str = ""
    engineer_llm_model: str = "deepseek-v4-pro"

    # 人格 AI（轻量模型，聊天运行时）
    persona_llm_adapter: str = "deepseek"
    persona_llm_base_url: str = "https://api.deepseek.com/v1"
    persona_llm_api_key: str = ""
    persona_llm_model: str = "deepseek-flash"

    # 配额与上下文窗口
    quota_gen_daily: int = 20
    quota_chat_daily: int = 100
    chat_history_window: int = 20

    # 场景锁定：一个账号一个主场景，切换受确认 + 冷却约束（见 scenes.py）
    scene_switch_cooldown_days: int = 30

    # 演示 / 评审账号：固定账号让评委绕过注册限流直接登录（见 demo.py）。
    # 上线想关掉就设 DEMO_USER_ENABLED=false，登录页的填充入口会自动隐藏。
    demo_user_enabled: bool = True
    demo_username: str = "demo"
    demo_password: str = "yanzhu2026"
    demo_quota_gen: int = 200
    demo_quota_chat: int = 2000
    # 演示账号的初始场景（care = 心理陪伴，与 90 秒演示动线一致）
    demo_scene: str = "care"

    # 限流开关：仅供反复跑验收时使用（注册 15min/5IP 连跑几套测试就打满）。
    # app_env=prod 时无论怎么设都强制开启，见 ratelimit.py。
    rate_limit_disabled: bool = False

    # 部署安全：生产环境不允许通配 CORS；反向代理也必须显式列入可信地址。
    cors_origins: str = "*"
    allowed_hosts: str = "*"
    trusted_proxy_ips: str = "*"

    @property
    def rate_limit_active(self) -> bool:
        return not (self.rate_limit_disabled and self.app_env != "prod")

    @property
    def db_file(self) -> Path:
        p = Path(self.db_path)
        return p if p.is_absolute() else APP_ROOT / p

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in ("prod", "production")

    def cors_origin_list(self) -> List[str]:
        if self.cors_origins.strip() == "*":
            return ["*"]
        return [v.strip().rstrip("/") for v in self.cors_origins.split(",") if v.strip()]

    def allowed_host_list(self) -> List[str]:
        if self.allowed_hosts.strip() == "*":
            return ["*"]
        return [v.strip() for v in self.allowed_hosts.split(",") if v.strip()]

    def trusted_proxy_list(self) -> List[str]:
        if self.trusted_proxy_ips.strip() == "*":
            return ["*"]
        return [v.strip() for v in self.trusted_proxy_ips.split(",") if v.strip()]

    @model_validator(mode="after")
    def normalize_env(self):
        self.app_env = self.app_env.strip().lower()
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


def validate_production_settings(settings: Settings) -> List[str]:
    """生产启动自检：只做部署安全硬约束，不影响 framework/dev 演示环境。"""
    if not settings.is_production:
        return []
    errors: List[str] = []
    weak_secret = (
        len(settings.jwt_secret.strip()) < 32
        or settings.jwt_secret == "dev-secret-please-change-me-in-production-0123456789abcdef"
        or settings.jwt_secret == "please-change-me"
    )
    if weak_secret:
        errors.append("JWT_SECRET 须是至少 32 字符的随机密钥")
    if settings.cors_origin_list() == ["*"]:
        errors.append("生产环境 CORS_ORIGINS 禁止使用通配符")
    if settings.allowed_host_list() == ["*"]:
        errors.append("生产环境 ALLOWED_HOSTS 禁止使用通配符")
    if settings.trusted_proxy_list() == ["*"]:
        errors.append("生产环境 TRUSTED_PROXY_IPS 禁止使用通配符")
    if settings.demo_user_enabled:
        errors.append("生产环境 DEMO_USER_ENABLED 须为 false")
    if settings.rate_limit_disabled:
        errors.append("生产环境 RATE_LIMIT_DISABLED 须为 false")
    return errors
