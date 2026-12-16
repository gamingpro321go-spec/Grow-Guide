"""Environment-driven application configuration.

Every secret is read from the environment (or a local ``.env`` that is never
committed). Nothing in this module may be imported by the dashboard build.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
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
    secret_key: str = Field(default="dev-insecure-change-me", min_length=8)
    access_token_expire_minutes: int = 60 * 8
    jwt_algorithm: str = "HS256"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # Bootstrap administrator. Created on first start only when both are set.
    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: str | None = None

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

    # --- Background jobs -------------------------------------------------
    redis_url: str = "redis://localhost:6379/0"
    # When true, jobs run inline in the API process. Required for local use
    # without Redis; never enable in production.
    jobs_run_inline: bool = True

    # --- Storage ---------------------------------------------------------
    storage_backend: Literal["local", "s3"] = "local"
    storage_local_root: Path = REPO_ROOT / "storage"
    s3_endpoint_url: str | None = None
    s3_bucket: str | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    s3_region: str = "auto"

    # --- AI providers (Milestone 4) --------------------------------------
    anthropic_api_key: str | None = None
    google_api_key: str | None = None
    default_ai_provider: Literal["claude", "gemini"] = "claude"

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
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
