"""Automated regression tests for the complete email verification lifecycle.

Covers:
- Token generation, hashing, database persistence, and expiry.
- Frontend URL parameter alignment (?token=...).
- Prevention and detection of fake diagnostic tokens (e.g. diagnostic_test_token_12345).
- Resend token invalidation and supersession mechanics.
- Replay prevention on consumed tokens with informative error details.
- Secret safety (tokens/passwords never leaked in responses or logs).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.db.models import AuthActionToken, User
from app.main import create_app
from app.services.account_service import verify_email_with_token
from app.services.email_service import DevOutboxEmailProvider, EmailService


def _build_test_client(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> tuple[TestClient, Settings, Path]:
    outbox_dir = tmp_path / "dev_emails"
    db_path = tmp_path / "test_lifecycle.db"

    monkeypatch.setenv("MEMORA_ENV", "development")
    monkeypatch.setenv("MEMORA_SECRET_KEY", "test-secret-key-for-lifecycle-testing-32chars")
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_EMAIL_MODE", "dev_outbox")
    monkeypatch.setenv("MEMORA_EMAIL_DEV_DIR", str(outbox_dir))
    monkeypatch.setenv("MEMORA_REQUIRE_EMAIL_VERIFICATION", "true")
    monkeypatch.setenv("MEMORA_RATE_LIMIT_BACKEND", "in_memory")
    monkeypatch.setenv("MEMORA_SESSION_COOKIE_SECURE", "false")
    monkeypatch.delenv("MEMORA_SMTP_HOST", raising=False)
    monkeypatch.delenv("MEMORA_SMTP_USERNAME", raising=False)
    monkeypatch.delenv("MEMORA_SMTP_PASSWORD", raising=False)

    from app.config import load_settings
    settings: Settings = load_settings(env_path=Path("__nonexistent__.env"))
    app = create_app(settings=settings)
    client = TestClient(app, base_url="http://localhost:5173")
    return client, settings, outbox_dir


def _read_outbox(outbox_dir: Path) -> list[dict[str, Any]]:
    if not outbox_dir.exists():
        return []
    files = sorted(outbox_dir.glob("*.json"), key=lambda f: f.stat().st_mtime)
    results = []
    for f in files:
        results.append(json.loads(f.read_text(encoding="utf-8")))
    return results


def _extract_token_from_body(body: str) -> str:
    # URL in email: http://localhost:5173/verify-email?token=<token>
    marker = "token="
    idx = body.find(marker)
    assert idx != -1, f"No token marker found in body: {body}"
    token_part = body[idx + len(marker):]
    # token stops at whitespace or newline
    return token_part.split()[0].strip()


def test_complete_verification_lifecycle_with_resend_and_replay_protection(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Validate full registration, verification, resend invalidation, and replay protection."""
    caplog.set_level(logging.INFO)
    client, settings, outbox_dir = _build_test_client(monkeypatch, tmp_path)

    with client:
        # 1. Register a new user
        reg_resp = client.post(
            "/auth/register",
            json={
                "name": "Jordan Lee",
                "company_name": "Acme Lifecycle Inc",
                "email": "jordan@acme.test",
                "password": "StrongPassword99!",
            },
        )
        assert reg_resp.status_code == 201
        assert "jordan@acme.test" in reg_resp.json()["user"]["email"]

        # Ensure no token or verification URL is returned directly in registration response
        reg_body_str = json.dumps(reg_resp.json()).lower()
        assert "token" not in reg_body_str
        assert "verify-email" not in reg_body_str

        # 2. Inspect outbound email
        emails = _read_outbox(outbox_dir)
        assert len(emails) == 1
        assert emails[0]["to_email"] == "jordan@acme.test"
        assert emails[0]["category"] == "email_verification"
        token_1 = _extract_token_from_body(emails[0]["text_body"])
        assert len(token_1) > 20

        # Check database: user is unverified, action token exists with used_at=None
        with client.app.state.session_factory() as db:
            user = db.scalar(select(User).where(User.email == "jordan@acme.test"))
            assert user is not None
            assert user.email_verified is False
            assert user.email_verified_at is None

            tokens = db.scalars(select(AuthActionToken).where(AuthActionToken.user_id == user.id)).all()
            assert len(tokens) == 1
            assert tokens[0].used_at is None
            assert tokens[0].purpose == "email_verification"

        # 3. Unverified user login is blocked
        login_blocked = client.post(
            "/auth/login",
            json={"email": "jordan@acme.test", "password": "StrongPassword99!"},
        )
        assert login_blocked.status_code == 403
        assert "verify" in login_blocked.json()["error"].lower()

        # 4. Reproduce fake/diagnostic token rejection (e.g. diagnostic_test_token_12345)
        fake_resp = client.post(
            "/auth/verify-email",
            json={"token": "diagnostic_test_token_12345"},
        )
        assert fake_resp.status_code == 400
        assert "invalid or has expired" in fake_resp.json()["error"].lower()

        # 5. User requests a resend of verification email
        resend_resp = client.post(
            "/auth/resend-verification",
            json={"email": "jordan@acme.test"},
        )
        assert resend_resp.status_code == 200

        emails_after_resend = _read_outbox(outbox_dir)
        assert len(emails_after_resend) == 2
        token_2 = _extract_token_from_body(emails_after_resend[1]["text_body"])
        assert token_2 != token_1

        # Check database: token_1 is now marked used_at (superseded), token_2 is pending
        with client.app.state.session_factory() as db:
            user = db.scalar(select(User).where(User.email == "jordan@acme.test"))
            tokens = db.scalars(
                select(AuthActionToken)
                .where(AuthActionToken.user_id == user.id)
                .order_by(AuthActionToken.id.asc())
            ).all()
            assert len(tokens) == 2
            assert tokens[0].used_at is not None  # Token 1 was superseded
            assert tokens[1].used_at is None      # Token 2 is active

        # 6. Attempting to verify with superseded token_1 gives specific informative message
        superseded_resp = client.post(
            "/auth/verify-email",
            json={"token": token_1},
        )
        assert superseded_resp.status_code == 400
        assert "replaced by a newer one" in superseded_resp.json()["error"].lower()

        # 7. Attempting to verify with expired token is rejected
        with client.app.state.session_factory() as db:
            with pytest.raises(Exception) as exc_info:
                verify_email_with_token(
                    db,
                    raw_token=token_2,
                    now_fn=lambda: datetime.now(timezone.utc) + timedelta(hours=25),
                )
            assert exc_info.value.status_code == 400
            assert "invalid or has expired" in exc_info.value.detail.lower()

        # 8. Verifying with active token_2 succeeds
        ok_resp = client.post(
            "/auth/verify-email",
            json={"token": token_2},
        )
        assert ok_resp.status_code == 200
        assert ok_resp.json()["user"]["email_verified"] is True

        # Database confirms email_verified is True
        with client.app.state.session_factory() as db:
            user = db.scalar(select(User).where(User.email == "jordan@acme.test"))
            assert user.email_verified is True
            assert user.email_verified_at is not None

        # 9. Replaying token_2 after successful verification gives clear guidance
        replay_resp = client.post(
            "/auth/verify-email",
            json={"token": token_2},
        )
        assert replay_resp.status_code == 400
        assert "already been used" in replay_resp.json()["error"].lower()
        assert "already verified" in replay_resp.json()["error"].lower()

        # 10. Login now succeeds
        login_ok = client.post(
            "/auth/login",
            json={"email": "jordan@acme.test", "password": "StrongPassword99!"},
        )
        assert login_ok.status_code == 200
        assert login_ok.json()["user"]["email_verified"] is True

        # 11. Verify logs never contained raw tokens or plaintext passwords
        log_text = "\n".join(rec.getMessage() for rec in caplog.records)
        assert token_1 not in log_text
        assert token_2 not in log_text
        assert "StrongPassword99!" not in log_text
