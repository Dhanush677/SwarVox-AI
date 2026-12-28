from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "SwarVox AI"
    environment: str = "local"
    api_v1_prefix: str = "/api/v1"
    demo_business_name: str = "SwarVox Demo Business"
    secret_key: str = "local-development-only-change-me"
    webhook_secret: str = "local-development-only-webhook-secret"
    database_url: str = "sqlite:///./swarvox.db"
    backend_cors_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:5174,http://127.0.0.1:5174"
    )
    session_lifetime_seconds: int = Field(default=12 * 60 * 60, ge=60, le=365 * 24 * 60 * 60)
    session_cookie_name: str = "swarvox_session"
    session_cookie_path: str = "/api/v1"
    session_cookie_samesite: Literal["lax"] = "lax"
    csrf_signing_secret: str = "local-development-only-change-me-csrf"
    login_rate_limit_window_seconds: int = Field(default=900, ge=1, le=86_400)
    login_rate_limit_threshold: int = Field(default=5, ge=1, le=100)
    login_rate_limit_max_entries: int = Field(default=10_000, ge=2, le=1_000_000)
    telephony_provider: str = "mock"
    default_caller_id: str = "+910000000000"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.8-flash"

    log_level: str = "INFO"

    model_config = SettingsConfigDict(env_file=Path(__file__).resolve().parents[2] / ".env", env_file_encoding="utf-8", extra="ignore")

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.backend_cors_origins.split(",") if origin.strip()]

    @property
    def is_local(self) -> bool:
        return self.environment.lower() in {"local", "dev", "development", "test"}

    @property
    def session_cookie_secure(self) -> bool:
        # Only explicitly local HTTP development may disable Secure; tests use HTTPS.
        return self.environment.lower() not in {"local", "dev", "development"}

    @model_validator(mode="after")
    def validate_production_auth_secrets(self) -> "Settings":
        if self.is_local:
            return self

        secret = self.csrf_signing_secret
        normalized = secret.strip().casefold()
        unsafe_values = {
            "local-development-only-change-me-csrf",
            "local-development-only-change-me",
            "local-development-only-webhook-secret",
            "change-me",
            "changeme",
            "placeholder",
        }
        if (
            len(secret.encode("utf-8")) < 32
            or len(set(secret)) < 12
            or normalized in unsafe_values
            or any(marker in normalized for marker in ("change-me", "replace-with", "placeholder"))
            or secret in {self.secret_key, self.webhook_secret}
        ):
            raise ValueError(
                "CSRF_SIGNING_SECRET must be a unique, strong secret outside local development"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
