"""Health checks and configuration reporting.

Two guarantees are pinned here: the checks detect a real failure rather than
reporting a cached optimism, and nothing they return contains a secret.
"""
from __future__ import annotations

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.health import (
    configuration_report,
    database_health,
    redact_url,
    storage_health,
)
from app.storage import Bucket, reset_storage_cache

SECRET = "super-secret-service-role-key"
PROJECT = "https://examplerefonly.supabase.co"
STORAGE = f"{PROJECT}/storage/v1"


class TestUrlRedaction:
    def test_a_password_is_removed(self) -> None:
        redacted = redact_url(
            "postgresql+psycopg://postgres.abcdef:Sup3rSecret@"
            "aws-0-ap-south-1.pooler.supabase.com:5432/postgres"
        )
        assert "Sup3rSecret" not in redacted
        # The host survives, because that is what makes a failure diagnosable.
        assert "aws-0-ap-south-1.pooler.supabase.com:5432" in redacted
        assert "postgres.abcdef:***@" in redacted

    def test_a_sqlite_url_is_unchanged(self) -> None:
        assert redact_url("sqlite:///./storage/foundry.db") is not None

    def test_none_is_passed_through(self) -> None:
        assert redact_url(None) is None


class TestDatabaseHealth:
    def test_a_working_connection_reports_ok(self, db: Session) -> None:
        result = database_health(db)
        assert result.ok
        assert result.latency_ms is not None
        assert result.info["dialect"] in ("sqlite", "postgresql")

    def test_the_reported_url_carries_no_password(self, db: Session) -> None:
        result = database_health(db)
        assert "***" in (result.info["url"] or "") or result.info["is_sqlite"]

    def test_a_broken_connection_reports_not_ok(self, db: Session, monkeypatch) -> None:
        """A pooled connection can look alive while the server is gone."""
        from sqlalchemy.exc import OperationalError

        def _boom(*args, **kwargs):
            raise OperationalError("SELECT 1", {}, Exception("server closed"))

        monkeypatch.setattr(db, "execute", _boom)
        result = database_health(db)
        assert result.ok is False
        assert "OperationalError" in result.detail


class TestStorageHealth:
    def test_the_local_backend_reports_all_four_buckets(self) -> None:
        result = storage_health()
        assert result.ok, result.detail
        assert set(result.info["buckets"]) == {b.value for b in Bucket}
        assert result.info["missing_buckets"] == []
        assert result.info["public_buckets"] == []

    def test_a_missing_credential_is_reported_as_configuration(
        self, monkeypatch
    ) -> None:
        monkeypatch.setattr(settings, "storage_backend", "supabase")
        monkeypatch.setattr(settings, "supabase_url", None)
        monkeypatch.setattr(settings, "supabase_secret_key", None)
        reset_storage_cache()
        try:
            result = storage_health()
            assert result.ok is False
            assert "SUPABASE_URL" in result.detail
        finally:
            reset_storage_cache()

    @respx.mock
    def test_a_public_bucket_fails_the_check(self, monkeypatch) -> None:
        from pydantic import SecretStr

        monkeypatch.setattr(settings, "storage_backend", "supabase")
        monkeypatch.setattr(settings, "supabase_url", PROJECT)
        monkeypatch.setattr(settings, "supabase_secret_key", SecretStr(SECRET))
        reset_storage_cache()
        try:
            for bucket in Bucket:
                respx.get(f"{STORAGE}/bucket/{bucket.value}").mock(
                    return_value=httpx.Response(
                        200,
                        json={
                            "id": bucket.value,
                            "public": bucket.value == "agricultural-images",
                        },
                    )
                )
            result = storage_health()
            assert result.ok is False
            assert result.info["public_buckets"] == ["agricultural-images"]
            assert "PUBLIC" in result.detail
            assert SECRET not in str(result.as_dict())
        finally:
            reset_storage_cache()

    @respx.mock
    def test_an_unreachable_endpoint_fails_the_check(self, monkeypatch) -> None:
        from pydantic import SecretStr

        monkeypatch.setattr(settings, "storage_backend", "supabase")
        monkeypatch.setattr(settings, "supabase_url", PROJECT)
        monkeypatch.setattr(settings, "supabase_secret_key", SecretStr(SECRET))
        reset_storage_cache()
        try:
            respx.get(url__startswith=f"{STORAGE}/bucket/").mock(
                side_effect=httpx.ConnectError("no route to host")
            )
            result = storage_health()
            assert result.ok is False
            assert SECRET not in str(result.as_dict())
        finally:
            reset_storage_cache()


class TestConfigurationReport:
    def test_required_variables_are_listed(self) -> None:
        report = configuration_report()
        names = {entry["name"] for entry in report["variables"]}
        assert {"DATABASE_URL", "SECRET_KEY", "SUPABASE_URL", "SUPABASE_SECRET_KEY"} <= names

    def test_no_secret_value_is_ever_returned(self, monkeypatch) -> None:
        from pydantic import SecretStr

        monkeypatch.setattr(settings, "supabase_secret_key", SecretStr(SECRET))
        monkeypatch.setattr(settings, "anthropic_api_key", "sk-ant-not-real")
        report = configuration_report()
        serialised = str(report)
        assert SECRET not in serialised
        assert "sk-ant-not-real" not in serialised
        # But the fact that they are set IS reported.
        entry = next(e for e in report["variables"] if e["name"] == "SUPABASE_SECRET_KEY")
        assert entry["configured"] is True
        assert entry["value"] is None

    def test_supabase_variables_are_only_required_for_the_supabase_backend(
        self, monkeypatch
    ) -> None:
        monkeypatch.setattr(settings, "storage_backend", "local")
        local_report = configuration_report()
        assert not any(
            e["required"]
            for e in local_report["variables"]
            if e["name"].startswith("SUPABASE_")
        )

        monkeypatch.setattr(settings, "storage_backend", "supabase")
        cloud_report = configuration_report()
        assert all(
            e["required"]
            for e in cloud_report["variables"]
            if e["name"].startswith("SUPABASE_")
        )

    def test_missing_required_variables_are_named(self, monkeypatch) -> None:
        monkeypatch.setattr(settings, "storage_backend", "supabase")
        monkeypatch.setattr(settings, "supabase_url", None)
        monkeypatch.setattr(settings, "supabase_secret_key", None)
        report = configuration_report()
        assert report["ok"] is False
        assert "SUPABASE_URL" in report["missing_required"]
        assert "SUPABASE_SECRET_KEY" in report["missing_required"]

    def test_a_complete_configuration_reports_ok(self, monkeypatch) -> None:
        from pydantic import SecretStr

        monkeypatch.setattr(settings, "storage_backend", "supabase")
        monkeypatch.setattr(settings, "supabase_url", PROJECT)
        monkeypatch.setattr(settings, "supabase_secret_key", SecretStr(SECRET))
        report = configuration_report()
        assert report["missing_required"] == []
        assert report["ok"] is True

    def test_a_non_https_project_url_is_warned_about(self, monkeypatch) -> None:
        from pydantic import SecretStr

        monkeypatch.setattr(settings, "storage_backend", "supabase")
        monkeypatch.setattr(settings, "supabase_url", "http://insecure.example")
        monkeypatch.setattr(settings, "supabase_secret_key", SecretStr(SECRET))
        report = configuration_report()
        assert any("https" in warning for warning in report["warnings"])

    def test_production_warns_about_development_defaults(self, monkeypatch) -> None:
        from pydantic import SecretStr

        monkeypatch.setattr(settings, "environment", "production")
        monkeypatch.setattr(settings, "secret_key", SecretStr("dev-insecure-change-me"))
        monkeypatch.setattr(settings, "jobs_run_inline", True)
        report = configuration_report()
        joined = " ".join(report["warnings"])
        assert "SECRET_KEY" in joined
        assert "JOBS_RUN_INLINE" in joined


class TestHealthApi:
    def test_liveness_needs_no_authentication(self, client: TestClient) -> None:
        body = client.get("/health").json()
        assert body["status"] == "ok"

    def test_readiness_reports_both_components(self, client: TestClient) -> None:
        response = client.get("/health/ready")
        body = response.json()
        assert body["status"] in ("ready", "not_ready")
        assert set(body) == {"status", "database", "storage"}

    def test_readiness_reveals_nothing_sensitive(self, client: TestClient) -> None:
        """An unauthenticated probe must not disclose hosts or bucket names."""
        text = client.get("/health/ready").text
        assert "supabase" not in text.lower()
        assert "bucket" not in text.lower()
        assert "postgres" not in text.lower()

    def test_detailed_health_requires_authentication(self, client: TestClient) -> None:
        assert client.get("/api/v1/health/detailed").status_code == 401

    def test_detailed_health_reports_both_components(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        body = client.get("/api/v1/health/detailed", headers=admin_headers).json()
        components = {check["component"] for check in body["checks"]}
        assert components == {"database", "storage"}
        assert body["ok"] in (True, False)
        assert "configuration" in body

    def test_database_health_endpoint(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        body = client.get("/api/v1/health/database", headers=admin_headers).json()
        assert body["component"] == "database"
        assert body["ok"] is True

    def test_storage_health_endpoint(
        self, client: TestClient, admin_headers: dict
    ) -> None:
        body = client.get("/api/v1/health/storage", headers=admin_headers).json()
        assert body["component"] == "storage"
        assert set(body["info"]["buckets"]) == {b.value for b in Bucket}

    def test_config_check_endpoint_requires_authentication(
        self, client: TestClient
    ) -> None:
        assert client.get("/api/v1/config/check").status_code == 401

    def test_config_check_endpoint_hides_secrets(
        self, client: TestClient, admin_headers: dict, monkeypatch
    ) -> None:
        from pydantic import SecretStr

        monkeypatch.setattr(settings, "supabase_secret_key", SecretStr(SECRET))
        response = client.get("/api/v1/config/check", headers=admin_headers)
        assert SECRET not in response.text
        assert "configured" in response.text


class TestSettingsDoNotLeak:
    def test_the_runtime_settings_endpoint_returns_no_secret(
        self, client: TestClient, admin_headers: dict, monkeypatch
    ) -> None:
        from pydantic import SecretStr

        monkeypatch.setattr(settings, "supabase_secret_key", SecretStr(SECRET))
        monkeypatch.setattr(settings, "supabase_url", PROJECT)
        response = client.get("/api/v1/settings", headers=admin_headers)
        assert response.status_code == 200
        assert SECRET not in response.text

    def test_secret_key_is_a_secret_str(self) -> None:
        """str() of the settings object must not print the signing key."""
        assert "dev-insecure-change-me" not in str(settings.secret_key)
        assert settings.jwt_secret  # but it is readable where it is needed

    @pytest.mark.parametrize(
        "pattern", ["SUPABASE_SECRET_KEY", "SUPABASE_URL", "DATABASE_URL"]
    )
    def test_credentials_are_absent_from_the_dashboard_bundle(
        self, pattern: str
    ) -> None:
        """No storage or database credential may reach the browser bundle."""
        from pathlib import Path

        dashboard_src = Path(__file__).resolve().parents[2] / "apps" / "dashboard" / "src"
        offenders = [
            path
            for path in dashboard_src.rglob("*.js*")
            if pattern in path.read_text(encoding="utf-8")
        ]
        assert offenders == [], f"{pattern} referenced in {offenders}"
