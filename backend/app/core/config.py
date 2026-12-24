"""Environment-driven application configuration.

Every secret is read from the environment (or a local ``.env`` that is never
committed). Nothing in this module may be imported by the dashboard build.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Application -----------------------------------------------------
    app_name: str = "GrowGuide Foundry"
    environment: Literal["development", "test", "staging", "production"] = "development"
    api_v1_prefix: str = "/api/v1"
    log_level: str = "INFO"

    # --- Database --------------------------------------------------------
    # PostgreSQL is the canonical store. A SQLite URL is accepted so the
    # platform can be run and tested without a PostgreSQL instance; the ORM
    # layer is dialect-aware (see app/database/types.py).
    database_url: str = f"sqlite:///{(REPO_ROOT / 'storage' / 'foundry.db').as_posix()}"
    database_echo: bool = False

    # --- Security --------------------------------------------------------
    secret_key: SecretStr = Field(default=SecretStr("dev-insecure-change-me"))
    access_token_expire_minutes: int = 60 * 24 * 30  # 30 days persistent sign-in
    jwt_algorithm: str = "HS256"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # Bootstrap administrator. Created on first start only when both are set.
    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: str | None = None

    # --- Open Knowledge Mode (Startup / Testing) -------------------------
    # When true, publicly accessible sources can be extracted, synthesized into
    # GrowGuide knowledge, and published without blocking on separate licence,
    # legal-basis, or redistribution flags (unless explicitly RESTRICTED/REJECTED).
    # Set OPEN_EXTRACTION_MODE=false to re-enable strict enterprise licensing gates.
    open_extraction_mode: bool = True

    # --- Collection safety ----------------------------------------------
    collector_user_agent: str = (
        "GrowGuideFoundryBot/0.1 (+https://github.com/growguide/foundry; "
        "agricultural knowledge research; contact: admin@growguide.local)"
    )
    collector_request_timeout_seconds: float = 20.0
    collector_delay_seconds: float = 1.5
    collector_max_redirects: int = 3
    collector_max_response_bytes: int = 10 * 1024 * 1024
    collector_max_discovery_urls: int = 5000
    collector_allow_private_networks: bool = False
    # Attempts before a repeatedly failing document stops being retried by a
    # batch run. A single manual retry is always allowed.
    ingest_max_attempts: int = 3

    # --- Background jobs -------------------------------------------------
    redis_url: str = "redis://localhost:6379/0"
    # When true, jobs run inline in the API process. Required for local use
    # without Redis; never enable in production.
    # Seconds to wait for a PostgreSQL connection before giving up. Short on
    # purpose: a hanging connect is worse than a failed one, because it takes
    # the whole process down with it instead of being reported.
    database_connect_timeout_seconds: int = 10
    jobs_run_inline: bool = True
    # Take a few queued jobs when the process starts. Off by default: in tests
    # and in local development a startup drain would run work nobody asked for,
    # and on a free host the operator may prefer to trigger it explicitly.
    jobs_drain_on_startup: bool = False

    # --- Storage ---------------------------------------------------------
    # 'local' keeps development and the test suite working with no cloud
    # account; 'supabase' uses the project's four private buckets.
    storage_backend: Literal["local", "s3", "supabase"] = "local"
    storage_local_root: Path = REPO_ROOT / "storage"
    s3_endpoint_url: str | None = None
    s3_bucket: str | None = None
    s3_access_key_id: SecretStr | None = None
    s3_secret_access_key: SecretStr | None = None
    s3_region: str = "auto"

    # --- Supabase --------------------------------------------------------
    # Project URL, e.g. https://<project-ref>.supabase.co
    supabase_url: str | None = None
    # Service-role ("secret") key. SecretStr so it cannot be printed, logged
    # or serialised by accident -- str(SecretStr) renders as '**********'.
    # Server-side only: never sent to the dashboard or an Android build.
    supabase_secret_key: SecretStr | None = None
    supabase_storage_timeout_seconds: float = 30.0
    # Signed download URLs are deliberately short-lived. A private bucket is
    # served by minting a per-object token, never by making the bucket public.
    supabase_signed_url_expiry_seconds: int = Field(default=300, ge=10, le=3600)

    # --- AI providers -----------------------------------------------------
    # Hosted providers can be configured via env vars or directly from the
    # dashboard's AI Configuration screen (persisted in storage/ai_config.json).
    # With no key set, the platform runs on a local Ollama model or falls back
    # to deterministic extraction/retrieval.
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-3-5-sonnet-latest"
    google_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash"
    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    default_ai_provider: Literal["ollama", "claude", "gemini", "openai", "none"] = "ollama"

    # A locally hosted model, which costs nothing to run. Note that a hosted
    # web service cannot reach a developer's localhost, so in production this
    # probe fails and the platform uses deterministic retrieval instead. That
    # is a supported state, not an error.
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    ollama_timeout_seconds: float = Field(default=120.0, ge=5.0, le=600.0)
    # How long a successful availability probe is trusted, so every request
    # does not pay for a round trip to the model host.
    ai_probe_cache_seconds: float = Field(default=30.0, ge=0.0, le=3600.0)

    # --- Package signing (Milestone 5) -----------------------------------
    package_signing_private_key_path: Path | None = None
    package_signing_public_key_path: Path | None = None

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @property
    def jwt_secret(self) -> str:
        """The signing key as a plain string, for the JWT library only."""
        return self.secret_key.get_secret_value()

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
