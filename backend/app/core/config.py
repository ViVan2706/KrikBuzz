from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded strictly from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_env: Literal["development", "test", "production"] = "development"
    app_name: str = "Krikbuzz Live"
    instance_id: str = "api-local"

    # Security & JWT
    jwt_secret_key: str = "dev-only-insecure-secret-change-in-production-32bytes"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    refresh_cookie_name: str = "kb_refresh_token"
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"

    # CORS
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # Database & Redis
    database_url: str = "postgresql+asyncpg://krikbuzz:krikbuzz_dev_password@localhost:5432/krikbuzz"
    redis_url: str = "redis://localhost:6379/0"

    # Google OIDC
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:3000/auth/google/callback"
    google_jwks_url: str = "https://www.googleapis.com/oauth2/v3/certs"

    # Groq & Push
    groq_api_key: str = ""
    groq_model: str = "llama-3.1-8b-instant"
    groq_moderation_model: str = "llama-3.1-8b-instant"
    groq_ball_commentary_mode: Literal["all", "key_events", "off"] = "key_events"
    groq_timeout_seconds: float = 8.0
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:admin@krikbuzz.dev"

    # Simulator & External Live Feed API
    simulator_enabled: bool = True
    simulator_interval_seconds: float = 3.0
    demo_overs_limit: int = 50
    feed_api_base_url: str = "https://cwcfinal23simulatorapi.onrender.com"
    feed_sync_interval_seconds: float = 3.0

    # Seed defaults
    seed_admin_email: str = "admin@krikbuzz.dev"
    seed_admin_password: str = "Admin@KrikBuzz2026!"
    seed_fan_email: str = "fan@krikbuzz.dev"
    seed_fan_password: str = "Fan@KrikBuzz2026!"

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, v: str) -> str:
        url = v.strip()
        if url.startswith("postgres://"):
            url = "postgresql+asyncpg://" + url[len("postgres://") :]
        elif url.startswith("postgresql://"):
            url = "postgresql+asyncpg://" + url[len("postgresql://") :]
        if url.startswith("postgresql+asyncpg://") and "sslmode=" in url:
            url = url.replace("sslmode=", "ssl=")
        return url

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_secret_length(cls, v: str) -> str:
        if len(v) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters")
        return v

    @model_validator(mode="after")
    def enforce_production_security(self) -> "Settings":
        if self.app_env == "production":
            if "change-in-production" in self.jwt_secret_key or "change-me" in self.jwt_secret_key:
                raise ValueError("Production JWT_SECRET_KEY must be overridden via environment")
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
