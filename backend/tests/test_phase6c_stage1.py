"""Tests for MEMORA Phase 6C Stage 1: Production Hardening.

Covers:
- SQLite WAL mode, busy_timeout, synchronous, and foreign_keys pragmas.
- Online hot backup creation, SHA-256 sidecars, and integrity verification.
- Restore verification using separate database copies without overwriting live files.
- Preservation of existing database records.
- Strict production configuration validation (localhost rejection, SMTP requirements, CORS).
- Development configuration remaining functional.
- HTTP security response headers and HTTPS HSTS enforcement.
- SMTP STARTTLS vs direct SSL/TLS provider behavior and error handling.
- Email delivery failure safety with zero token or secret exposure.
"""

from __future__ import annotations

import logging
import smtplib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import Settings, check_config, load_settings
from app.db.models import Company, User
from app.db.session import create_db_engine, get_sqlite_pragmas, init_db
from app.main import create_app
from app.services.email_service import (
    EmailDeliveryError,
    EmailService,
    OutboundEmail,
    SmtpEmailProvider,
)
from scripts.backup_db import (
    backup_database,
    restore_to_verification_target,
    verify_backup,
)

_TEST_SECRET_32 = "phase6c-stage1-test-secret-at-least-32-chars-long"


def test_sqlite_wal_pragmas_and_foreign_keys(tmp_path: Path) -> None:
    """Verify SQLite WAL mode, 5-second busy timeout, synchronous=NORMAL, and foreign keys."""
    db_path = tmp_path / "test_pragmas.db"
    engine = create_db_engine(db_path)
    try:
        init_db(engine)
        pragmas = get_sqlite_pragmas(engine)
        assert pragmas["foreign_keys"] == 1
        assert pragmas["busy_timeout"] == 5000
        # In SQLite: 1 corresponds to synchronous = NORMAL
        assert pragmas["synchronous"] == 1
        assert pragmas["journal_mode"] == "wal"
    finally:
        engine.dispose()


def test_backup_creation_and_integrity_verification(tmp_path: Path) -> None:
    """Verify online backup produces valid snapshot with SHA-256 sidecar and passing integrity check."""
    src_db = tmp_path / "source_live.db"
    engine = create_db_engine(src_db)
    try:
        init_db(engine)
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO company (id, name) VALUES (1, 'Acme Corp')")
            )
            conn.execute(
                text(
                    "INSERT INTO user (id, name, email, password_hash, role, company_id) "
                    "VALUES (1, 'Admin', 'admin@acme.test', 'hash', 'admin', 1)"
                )
            )
    finally:
        engine.dispose()

    backup_dir = tmp_path / "backups"
    backup_file, checksum = backup_database(source_path=src_db, backup_dir=backup_dir)

    assert backup_file.is_file()
    assert len(checksum) == 64
    sidecar = backup_file.with_name(f"{backup_file.name}.sha256")
    assert sidecar.is_file()
    assert checksum in sidecar.read_text(encoding="utf-8")

    verification = verify_backup(backup_file, reference_path=src_db)
    assert verification["status"] == "verified"
    assert verification["integrity_check"] == "ok"
    assert verification["checksum_sidecar_verified"] is True
    assert verification["reference_matched"] is True
    assert verification["table_counts"]["company"] == 1
    assert verification["table_counts"]["user"] == 1


def test_restore_verification_using_separate_target(tmp_path: Path) -> None:
    """Verify restore to a designated separate target and safety against accidental overwrites."""
    src_db = tmp_path / "source.db"
    engine = create_db_engine(src_db)
    try:
        init_db(engine)
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO company (id, name) VALUES (1, 'Restored Co')"))
    finally:
        engine.dispose()

    backup_file, _ = backup_database(source_path=src_db, backup_dir=tmp_path / "backups")

    target_restore = tmp_path / "verified_restore" / "restored.db"
    res = restore_to_verification_target(backup_file, target_restore)
    assert res["status"] == "restored_and_verified"
    assert res["table_counts"]["company"] == 1

    # Overwrite protection without explicit force flag
    with pytest.raises(FileExistsError):
        restore_to_verification_target(backup_file, target_restore, overwrite=False)


def test_existing_database_records_preserved_by_hardening() -> None:
    """Verify existing accounts in instance/memora_accounts.db remain intact."""
    live_db = Path(__file__).resolve().parent.parent / "instance" / "memora_accounts.db"
    assert live_db.is_file()
    engine = create_db_engine(live_db)
    try:
        init_db(engine)
        with engine.connect() as conn:
            companies = conn.execute(text("SELECT id, name FROM company")).fetchall()
            users = conn.execute(
                text("SELECT id, role, email_verified FROM user")
            ).fetchall()
        assert len(companies) >= 4
        assert len(users) >= 4
        assert any(c[1] == "Memora" for c in companies)
    finally:
        engine.dispose()


def test_production_configuration_validation_rules() -> None:
    """Verify validate_runtime() rejects unsafe production settings with clear errors."""
    # Weak secret rejected
    with pytest.raises(RuntimeError, match="MEMORA_SECRET_KEY must be set to a non-placeholder"):
        Settings(
            env="production",
            secret_key="short",
            frontend_base_url="https://app.memora.example",
            cors_origins=["https://app.memora.example"],
            require_email_verification=False,
        ).validate_runtime()

    # Localhost frontend URL rejected in production
    with pytest.raises(RuntimeError, match="MEMORA_FRONTEND_BASE_URL must be set to a valid non-localhost URL"):
        Settings(
            env="production",
            secret_key=_TEST_SECRET_32,
            frontend_base_url="http://localhost:5173",
            cors_origins=["https://app.memora.example"],
            require_email_verification=False,
        ).validate_runtime()

    # Localhost-only CORS rejected in production
    with pytest.raises(RuntimeError, match="MEMORA_CORS_ORIGINS contains only localhost"):
        Settings(
            env="production",
            secret_key=_TEST_SECRET_32,
            frontend_base_url="https://app.memora.example",
            cors_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
            require_email_verification=False,
        ).validate_runtime()

    # Email verification enabled without SMTP mode rejected in production
    with pytest.raises(RuntimeError, match="MEMORA_EMAIL_MODE must be set to 'smtp'"):
        Settings(
            env="production",
            secret_key=_TEST_SECRET_32,
            frontend_base_url="https://app.memora.example",
            cors_origins=["https://app.memora.example"],
            require_email_verification=True,
            email_mode="dev_outbox",
        ).validate_runtime()

    # Missing SMTP host rejected when email verification is required
    with pytest.raises(RuntimeError, match="MEMORA_SMTP_HOST must be set"):
        Settings(
            env="production",
            secret_key=_TEST_SECRET_32,
            frontend_base_url="https://app.memora.example",
            cors_origins=["https://app.memora.example"],
            require_email_verification=True,
            email_mode="smtp",
            smtp_host="",
        ).validate_runtime()

    # Valid production settings pass cleanly
    Settings(
        env="production",
        secret_key=_TEST_SECRET_32,
        frontend_base_url="https://app.memora.example",
        cors_origins=["https://app.memora.example"],
        require_email_verification=True,
        email_mode="smtp",
        smtp_host="smtp.sendgrid.net",
        smtp_port=587,
    ).validate_runtime()


def test_development_configuration_remains_functional() -> None:
    """Verify development mode permits localhost URLs, dev_outbox, and default CORS."""
    dev_settings = Settings(
        env="development",
        secret_key="",
        frontend_base_url="http://localhost:5173",
        cors_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        email_mode="dev_outbox",
        require_email_verification=True,
    )
    # validate_runtime() must not raise in development
    dev_settings.validate_runtime()
    audit = check_config(dev_settings)
    assert audit["status"] == "valid"
    assert audit["is_production"] is False


def test_check_config_fast_execution_and_summary() -> None:
    """Verify check_config() executes without ML imports and returns structured diagnostics."""
    res = check_config()
    assert res["status"] == "valid"
    assert "env" in res
    assert "assets_ready" in res
    assert "database_exists" in res


def test_security_response_headers_on_all_responses(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Verify security headers are injected on all API responses without breaking routes."""
    db_path = tmp_path / "headers_test.db"
    monkeypatch.setenv("MEMORA_ENV", "development")
    monkeypatch.setenv("MEMORA_SECRET_KEY", _TEST_SECRET_32)
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))

    settings = load_settings(env_path=Path("__nonexistent__.env"))
    app = create_app(settings=settings)
    with TestClient(app) as client:
        resp = client.get("/")
        assert resp.status_code == 200
        assert resp.headers.get("X-Content-Type-Options") == "nosniff"
        assert resp.headers.get("X-Frame-Options") == "DENY"
        assert resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
        # HSTS must not be set on HTTP / development
        assert "Strict-Transport-Security" not in resp.headers


def test_hsts_only_on_production_https(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Verify Strict-Transport-Security is attached strictly under production HTTPS."""
    db_path = tmp_path / "prod_headers.db"
    monkeypatch.setenv("MEMORA_ENV", "production")
    monkeypatch.setenv("MEMORA_SECRET_KEY", _TEST_SECRET_32)
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_FRONTEND_BASE_URL", "https://app.memora.example")
    monkeypatch.setenv("MEMORA_CORS_ORIGINS", "https://app.memora.example")
    monkeypatch.setenv("MEMORA_REQUIRE_EMAIL_VERIFICATION", "false")

    settings = load_settings(env_path=Path("__nonexistent__.env"))
    app = create_app(settings=settings)
    with TestClient(app) as client:
        # HTTP request: no HSTS
        http_resp = client.get("/")
        assert "Strict-Transport-Security" not in http_resp.headers

        # HTTPS request via reverse-proxy header: HSTS attached
        https_resp = client.get("/", headers={"X-Forwarded-Proto": "https"})
        assert https_resp.headers.get("Strict-Transport-Security") == "max-age=31536000; includeSubDomains"


def test_smtp_configuration_validation() -> None:
    """Verify SmtpEmailProvider validates host, port, and sender address."""
    with pytest.raises(EmailDeliveryError, match="host must not be empty"):
        SmtpEmailProvider(host="", port=587, from_email="no-reply@test.com")

    with pytest.raises(EmailDeliveryError, match="port must be between 1 and 65535"):
        SmtpEmailProvider(host="smtp.example.com", port=0, from_email="no-reply@test.com")

    with pytest.raises(EmailDeliveryError, match="from_email must be valid"):
        SmtpEmailProvider(host="smtp.example.com", port=587, from_email="invalid-address")


def test_smtp_starttls_and_ssl_provider_behavior(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify STARTTLS on port 587 and direct SMTP_SSL on port 465."""
    mock_smtp_inst = MagicMock()
    mock_smtp_cls = MagicMock(return_value=mock_smtp_inst)
    mock_smtp_inst.__enter__.return_value = mock_smtp_inst

    mock_ssl_inst = MagicMock()
    mock_ssl_cls = MagicMock(return_value=mock_ssl_inst)
    mock_ssl_inst.__enter__.return_value = mock_ssl_inst

    monkeypatch.setattr(smtplib, "SMTP", mock_smtp_cls)
    monkeypatch.setattr(smtplib, "SMTP_SSL", mock_ssl_cls)

    # 1. Port 587 uses SMTP + STARTTLS
    provider_587 = SmtpEmailProvider(
        host="smtp.example.com",
        port=587,
        from_email="no-reply@example.com",
        use_tls=True,
    )
    msg = OutboundEmail(
        to_email="user@example.com",
        subject="Test",
        text_body="Body",
        category="test",
    )
    provider_587.send(msg)
    mock_smtp_cls.assert_called_once_with("smtp.example.com", 587, timeout=10.0)
    mock_smtp_inst.starttls.assert_called_once()
    mock_smtp_inst.send_message.assert_called_once()

    # 2. Port 465 uses direct SMTP_SSL
    provider_465 = SmtpEmailProvider(
        host="smtp.example.com",
        port=465,
        from_email="no-reply@example.com",
    )
    provider_465.send(msg)
    mock_ssl_cls.assert_called_once_with("smtp.example.com", 465, timeout=10.0)
    mock_ssl_inst.send_message.assert_called_once()


def test_email_delivery_failure_safety_and_no_secret_leaks(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify SMTP network errors are caught safely and never log recipient, passwords, or tokens."""
    caplog.set_level(logging.INFO)

    def failing_smtp(*_args, **_kwargs):
        raise ConnectionRefusedError("Connection refused by test mock")

    monkeypatch.setattr(smtplib, "SMTP", failing_smtp)

    provider = SmtpEmailProvider(
        host="unreachable.test.host",
        port=587,
        from_email="no-reply@example.com",
    )
    service = EmailService(
        settings=Settings(
            frontend_base_url="https://app.example.com",
            email_verify_ttl_hours=24,
        ),
        provider=provider,
    )
    try:
        # Dispatching must not raise unhandled exception to caller
        res = service.send_verification_email(
            to_email="secret-recipient@example.com",
            name="Alice",
            token="secret_token_value_never_leak_12345",
            background=False,
        )
        assert res is None

        # Check logs: only category and error type are logged
        logs = "\n".join(rec.getMessage() for rec in caplog.records)
        assert "secret_token_value_never_leak_12345" not in logs
        assert "secret-recipient@example.com" not in logs
        assert "ConnectionRefusedError" in logs
    finally:
        service.dispose()
