"""Typed, validated configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Strip whitespace (incl. a Windows \r) so a CRLF .env cannot corrupt IDs and secrets.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", str_strip_whitespace=True)

    app_env: Literal["development", "production"] = "development"
    log_level: Literal["debug", "info", "warning", "error"] = "info"

    # Faultline's own database (ADR 0002): never the target system's.
    faultline_database_url: str = (
        "postgresql+psycopg://faultline:faultline@localhost:5432/faultline"
    )

    # Observability backends Faultline reads (read-only).
    prometheus_url: str = "http://localhost:9090"
    loki_url: str = "http://localhost:3100"
    tempo_url: str = "http://localhost:3200"
    grafana_url: str = "http://localhost:3000"
    grafana_public_url: str = "http://localhost:3000"
    grafana_admin_user: str = "admin"
    grafana_admin_password: SecretStr = SecretStr("admin")

    # Alertmanager webhook (ADR 0007): bearer token.
    alert_webhook_token: SecretStr = SecretStr("local-dev-webhook-token")

    # Grouping and lifecycle.
    grouping_window_s: int = Field(default=600, ge=30)
    auto_resolve_after_s: int = Field(default=300, ge=0)
    evidence_lookback_s: int = Field(default=900, ge=60)

    # Auth (ADR 0007).
    faultline_auth_mode: Literal["github", "disabled"] = "github"
    github_oauth_client_id: str = ""
    github_oauth_client_secret: SecretStr = SecretStr("")
    session_secret: SecretStr = SecretStr("change-me-in-dotenv-please")
    allowed_github_logins: str = ""  # comma-separated; empty = any GitHub user
    ui_base_url: str = "http://localhost:5173"
    api_base_url: str = "http://localhost:8000"

    @property
    def sync_database_url(self) -> str:
        """libpq URL for psycopg/Procrastinate (no SQLAlchemy driver suffix)."""
        return self.faultline_database_url.replace("postgresql+psycopg://", "postgresql://")


@lru_cache
def get_settings() -> Settings:
    return Settings()
