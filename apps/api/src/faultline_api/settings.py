"""Typed, validated configuration loaded from environment variables."""

from functools import lru_cache
from typing import TYPE_CHECKING, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

if TYPE_CHECKING:
    from faultline_investigator.llm.config import LLMSettings


class Settings(BaseSettings):
    # Strip whitespace (incl. a Windows \r) so a CRLF .env cannot corrupt IDs and secrets.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", str_strip_whitespace=True)

    app_env: Literal["development", "production"] = "development"
    log_level: Literal["debug", "info", "warning", "error"] = "info"
    log_format: Literal["text", "json"] = "text"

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
    # Viewer service-account token (scripts/cluster/grafana-viewer-token.sh). When set, it is
    # used instead of the admin login, which only needs to stay for local compose.
    grafana_api_token: SecretStr = SecretStr("")

    # Alertmanager webhook (ADR 0007): bearer token.
    alert_webhook_token: SecretStr = SecretStr("local-dev-webhook-token")

    # Grouping and lifecycle.
    grouping_window_s: int = Field(default=600, ge=30)
    auto_resolve_after_s: int = Field(default=300, ge=0)
    evidence_lookback_s: int = Field(default=900, ge=60)
    # A run queued or running longer than this is marked failed by the sweeper (ADR 0015).
    investigation_stale_after_s: int = Field(default=900, ge=60)
    # Nightly retention: finished queue jobs, LLM cache, raw evidence of long-resolved incidents.
    # Live-update streams per API process (all share one Postgres LISTEN connection).
    # Automatic investigations (opened/grew) per incident, and the minimum gap between them.
    # Manual re-runs are never capped. Protects the daily LLM budget from flapping incidents.
    auto_investigations_per_incident: int = Field(default=3, ge=0)
    auto_investigation_gap_s: int = Field(default=600, ge=0)
    sse_max_clients: int = Field(default=100, ge=1)
    # Size of the database volume, for the "database filling up" alert (Helm: storage.db).
    db_volume_bytes: int = Field(default=2 * 1024**3, ge=1)

    @field_validator("db_volume_bytes", mode="before")
    @classmethod
    def _kubernetes_quantity(cls, value: object) -> object:
        """Accept "2Gi"/"512Mi" as Helm writes them, as well as plain bytes."""
        units = {"Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4}
        if isinstance(value, str) and value[-2:] in units:
            return int(float(value[:-2]) * units[value[-2:]])
        return value

    retention_jobs_days: int = Field(default=7, ge=1)
    retention_llm_cache_days: int = Field(default=30, ge=1)
    retention_evidence_days: int = Field(default=30, ge=1)

    # Auth (ADR 0007).
    faultline_auth_mode: Literal["github", "disabled"] = "github"
    github_oauth_client_id: str = ""
    github_oauth_client_secret: SecretStr = SecretStr("")
    session_secret: SecretStr = SecretStr("change-me-in-dotenv-please")
    allowed_github_logins: str = ""  # comma-separated; empty = any GitHub user
    # Public demo (ADR 0011). PUBLIC_READ: anonymous visitors read everything as "guest";
    # writes still need sign-in. DEMO_ENABLED turns on the "break it" fault menu.
    public_read: bool = False
    demo_enabled: bool = False
    demo_chaos_token: SecretStr = SecretStr("")
    demo_service_url_template: str = "http://{service}:{port}"
    demo_toxiproxy_url: str = "http://toxiproxy:8474"
    demo_ip_salt: SecretStr = SecretStr("")
    demo_fault_s: int = 300
    demo_cooldown_s: int = 120
    demo_per_visitor_per_hour: int = 3
    # Reverse proxies in front of the API that append to X-Forwarded-For (Traefik = 1).
    # 0 trusts no header and uses the socket peer, so a client cannot pick its own IP.
    trusted_proxy_hops: int = Field(default=0, ge=0)
    # Only for throwaway clusters (k3d in CI): lets APP_ENV=production start with the
    # placeholder secrets from .env.example and the Helm devSecrets.
    allow_insecure_defaults: bool = False
    # Machine access for the in-cluster Chaos Lab (ADR 0010): a request with
    # "Authorization: Bearer <token>" acts as the user "chaos-lab". Empty disables it.
    automation_token: SecretStr = SecretStr("")
    # AI investigator (ADR 0008). Providers without a key are skipped.
    llm_provider_order: str = "gemini,groq,openrouter"
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-2.5-flash"
    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = "llama-3.3-70b-versatile"
    openrouter_api_key: SecretStr = SecretStr("")
    openrouter_model: str = "meta-llama/llama-3.3-70b-instruct:free"
    llm_mode: Literal["live", "record", "replay"] = "live"

    def insecure_defaults(self) -> list[str]:
        """Settings still at a placeholder that would be unsafe in production."""

        def placeholder(value: SecretStr) -> bool:
            v = value.get_secret_value()
            return v == "" or v.startswith("local-dev") or "change-me" in v

        problems = []
        if placeholder(self.alert_webhook_token):
            problems.append("ALERT_WEBHOOK_TOKEN")
        if self.faultline_auth_mode == "github" and placeholder(self.session_secret):
            problems.append("SESSION_SECRET")
        if self.faultline_auth_mode == "disabled":
            problems.append("FAULTLINE_AUTH_MODE=disabled")
        if self.demo_enabled and placeholder(self.demo_ip_salt):
            problems.append("DEMO_IP_SALT")
        if self.demo_enabled and placeholder(self.demo_chaos_token):
            problems.append("DEMO_CHAOS_TOKEN")
        automation = self.automation_token.get_secret_value()
        if automation and len(automation) < 32:
            problems.append("AUTOMATION_TOKEN (shorter than 32 characters)")
        return problems

    llm_cassette_path: str | None = None
    llm_max_calls_per_run: int = 8
    llm_max_tokens_per_run: int = 60_000
    llm_max_tool_calls_per_run: int = 6
    llm_max_daily_tokens: int = 500_000
    investigate_automatically: bool = True
    ui_base_url: str = "http://localhost:5173"
    api_base_url: str = "http://localhost:8000"

    def llm_settings(self) -> "LLMSettings":
        from faultline_investigator.llm.config import LLMSettings

        return LLMSettings(
            provider_order=self.llm_provider_order,
            gemini_api_key=self.gemini_api_key,
            gemini_model=self.gemini_model,
            groq_api_key=self.groq_api_key,
            groq_model=self.groq_model,
            openrouter_api_key=self.openrouter_api_key,
            openrouter_model=self.openrouter_model,
            mode=self.llm_mode,
            cassette_path=self.llm_cassette_path,
        )

    @property
    def sync_database_url(self) -> str:
        """libpq URL for psycopg/Procrastinate (no SQLAlchemy driver suffix)."""
        return self.faultline_database_url.replace("postgresql+psycopg://", "postgresql://")


@lru_cache
def get_settings() -> Settings:
    return Settings()
