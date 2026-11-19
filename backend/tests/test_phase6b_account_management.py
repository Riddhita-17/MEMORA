"""Phase 6B tests for workspace invitations, email verification, password reset, and dev email isolation."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text

from app.config import load_settings
from app.db.models import AuthActionToken, Invitation, User
from app.db.session import create_db_engine, init_db
from app.main import create_app
from app.services.account_service import reset_password_with_token, verify_email_with_token
from app.services.security import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    hash_password,
)

_TEST_SECRET = "phase6b-test-secret-key-at-least-32-chars"
_TOKEN_URL_RE = re.compile(r"\?token=([A-Za-z0-9_\-]+)")


def _build_client(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    env: str = "development",
    require_verification: bool = True,
    max_attempts: int = 5,
    base_url: str = "http://testserver",
) -> tuple[TestClient, Path, Path]:
    db_path = tmp_path / "phase6b_accounts.db"
    outbox_dir = tmp_path / "dev_emails"
    monkeypatch.setenv("MEMORA_ENV", env)
    monkeypatch.setenv("MEMORA_SECRET_KEY", _TEST_SECRET)
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_EMAIL_MODE", "dev_outbox")
    monkeypatch.setenv("MEMORA_EMAIL_DEV_DIR", str(outbox_dir))
    monkeypatch.setenv(
        "MEMORA_REQUIRE_EMAIL_VERIFICATION",
        "true" if require_verification else "false",
    )
    monkeypatch.setenv("MEMORA_LOGIN_MAX_ATTEMPTS", str(max_attempts))
    if env == "production":
        monkeypatch.setenv("MEMORA_FRONTEND_BASE_URL", "https://app.memora.example")
        monkeypatch.setenv("MEMORA_CORS_ORIGINS", "https://app.memora.example")
    else:
        monkeypatch.delenv("MEMORA_SESSION_COOKIE_SECURE", raising=False)
        monkeypatch.delenv("MEMORA_CORS_ORIGINS", raising=False)

    settings = load_settings(env_path=Path("__nonexistent__.env"))
    app = create_app(settings=settings)
    return TestClient(app, base_url=base_url), db_path, outbox_dir


def _csrf_headers(client: TestClient) -> dict[str, str]:
    token = client.cookies.get(CSRF_COOKIE_NAME) or ""
    return {CSRF_HEADER_NAME: token} if token else {}


def _read_outbox(outbox_dir: Path) -> list[dict]:
    if not outbox_dir.exists():
        return []
    files = sorted(outbox_dir.glob("*.json"))
    messages = [json.loads(p.read_text(encoding="utf-8")) for p in files]
    messages.sort(key=lambda m: (m.get("created_at", ""), m.get("id", "")))
    return messages


def _extract_token(message: dict) -> str:
    match = _TOKEN_URL_RE.search(message["text_body"])
    assert match is not None
    return match.group(1)


def _register_and_verify(
    client: TestClient,
    outbox_dir: Path,
    *,
    name: str,
    company_name: str,
    email: str,
    password: str = "StrongPass123!",
) -> tuple[dict, str]:
    reg = client.post(
        "/auth/register",
        json={
            "name": name,
            "company_name": company_name,
            "email": email,
            "password": password,
        },
    )
    assert reg.status_code == 201
    emails = [m for m in _read_outbox(outbox_dir) if m["to_email"] == email.lower()]
    assert emails
    token = _extract_token(emails[-1])
    verify_resp = client.post("/auth/verify-email", json={"token": token})
    assert verify_resp.status_code == 200
    return reg.json(), token


def test_legacy_migration_grandfathers_existing_users_while_new_users_require_verification(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Legacy accounts retain login access after migration; new signups must verify email."""
    db_path = tmp_path / "legacy_6a.db"
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE company (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name VARCHAR(160) NOT NULL,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE user (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name VARCHAR(120) NOT NULL,
                email VARCHAR(254) NOT NULL UNIQUE,
                password_hash VARCHAR(128) NOT NULL,
                role VARCHAR(30) NOT NULL DEFAULT 'admin',
                session_version INTEGER NOT NULL DEFAULT 1,
                company_id INTEGER NOT NULL REFERENCES company(id) ON DELETE CASCADE,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        conn.execute("INSERT INTO company (id, name) VALUES (1, 'Memora Legacy')")
        conn.execute(
            "INSERT INTO user (id, name, email, password_hash, role, session_version, company_id) "
            "VALUES (1, 'Legacy Admin', 'legacy@memora.test', ?, 'admin', 1, 1)",
            (hash_password("LegacyPass123!"),),
        )
        conn.commit()
    finally:
        conn.close()

    engine = create_db_engine(db_path)
    try:
        init_db(engine)
        inspector = inspect(engine)
        assert {"invitation", "auth_action_token"}.issubset(
            set(inspector.get_table_names())
        )
        user_cols = {c["name"] for c in inspector.get_columns("user")}
        assert {"email_verified", "email_verified_at"}.issubset(user_cols)
        with engine.connect() as sa_conn:
            row = sa_conn.execute(
                text(
                    'SELECT id, role, company_id, session_version, email_verified '
                    'FROM "user" WHERE email = :email'
                ),
                {"email": "legacy@memora.test"},
            ).one()
            assert row == (1, "admin", 1, 1, 1)
    finally:
        engine.dispose()

    outbox_dir = tmp_path / "dev_emails"
    monkeypatch.setenv("MEMORA_ENV", "development")
    monkeypatch.setenv("MEMORA_SECRET_KEY", _TEST_SECRET)
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_EMAIL_MODE", "dev_outbox")
    monkeypatch.setenv("MEMORA_EMAIL_DEV_DIR", str(outbox_dir))
    monkeypatch.setenv("MEMORA_REQUIRE_EMAIL_VERIFICATION", "true")
    monkeypatch.delenv("MEMORA_SESSION_COOKIE_SECURE", raising=False)
    monkeypatch.delenv("MEMORA_CORS_ORIGINS", raising=False)

    app = create_app(settings=load_settings(env_path=Path("__nonexistent__.env")))
    with TestClient(app) as client:
        # Existing grandfathered user logs in cleanly with verification enabled
        legacy_login = client.post(
            "/auth/login",
            json={"email": "legacy@memora.test", "password": "LegacyPass123!"},
        )
        assert legacy_login.status_code == 200
        assert legacy_login.json()["user"]["email_verified"] is True
        assert (
            client.post("/auth/logout", headers=_csrf_headers(client)).status_code
            == 200
        )

        # Newly registered user must verify email first
        reg = client.post(
            "/auth/register",
            json={
                "name": "New User",
                "company_name": "Fresh Co",
                "email": "new@fresh.test",
                "password": "StrongPass123!",
            },
        )
        assert reg.status_code == 201
        assert reg.json()["user"]["email_verified"] is False
        assert client.post(
            "/auth/login",
            json={"email": "new@fresh.test", "password": "StrongPass123!"},
        ).status_code == 403


def test_email_verification_flow_non_enumeration_replay_expiry_and_secret_safety(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify registration verification blocking, single-use/expiry, rate limits, and zero token leaks."""
    caplog.set_level(logging.INFO)
    client, _, outbox_dir = _build_client(monkeypatch, tmp_path, max_attempts=3)

    with client:
        reg = client.post(
            "/auth/register",
            json={
                "name": "Alice",
                "company_name": "Alpha Co",
                "email": "alice@alpha.test",
                "password": "StrongPass123!",
            },
        )
        assert reg.status_code == 201
        reg_json = reg.json()
        assert "token" not in json.dumps(reg_json).lower()
        assert "verify-email" not in json.dumps(reg_json).lower()

        emails = _read_outbox(outbox_dir)
        assert len(emails) == 1
        assert emails[0]["category"] == "email_verification"
        verify_token = _extract_token(emails[0])

        # Wrong password returns 401 (no unauthenticated account-state enumeration)
        bad_pw = client.post(
            "/auth/login",
            json={"email": "alice@alpha.test", "password": "WrongPassword!"},
        )
        assert bad_pw.status_code == 401

        # Valid password while unverified returns 403
        blocked = client.post(
            "/auth/login",
            json={"email": "alice@alpha.test", "password": "StrongPass123!"},
        )
        assert blocked.status_code == 403
        assert "verify" in blocked.json()["error"].lower()

        # Tampered token rejected cleanly
        assert (
            client.post("/auth/verify-email", json={"token": verify_token + "x"}).status_code
            == 400
        )

        # Resend returns identical generic response for existing and nonexistent emails
        r1 = client.post(
            "/auth/resend-verification",
            json={"email": "alice@alpha.test"},
        )
        r2 = client.post(
            "/auth/resend-verification",
            json={"email": "unknown@nobody.test"},
        )
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r1.json() == r2.json()

        # Third request succeeds, fourth within window triggers 429 rate limit
        assert (
            client.post(
                "/auth/resend-verification",
                json={"email": "unknown2@nobody.test"},
            ).status_code
            == 200
        )
        r4 = client.post(
            "/auth/resend-verification",
            json={"email": "alice@alpha.test"},
        )
        assert r4.status_code == 429
        assert int(r4.headers["Retry-After"]) >= 1

        # Older verification token was superseded when resend issued fresh token
        assert (
            client.post("/auth/verify-email", json={"token": verify_token}).status_code
            == 400
        )

        latest_emails = _read_outbox(outbox_dir)
        assert len(latest_emails) == 2
        latest_token = _extract_token(latest_emails[-1])

        # Verify expired token is rejected via service clock check
        with client.app.state.session_factory() as db:
            with pytest.raises(Exception) as exc_info:
                verify_email_with_token(
                    db,
                    raw_token=latest_token,
                    now_fn=lambda: datetime.now(timezone.utc) + timedelta(hours=25),
                )
            assert exc_info.value.status_code == 400

        # Valid unused token succeeds and replay fails
        ok = client.post("/auth/verify-email", json={"token": latest_token})
        assert ok.status_code == 200
        assert ok.json()["user"]["email_verified"] is True
        assert (
            client.post("/auth/verify-email", json={"token": latest_token}).status_code
            == 400
        )

        # Login succeeds once verified
        login_resp = client.post(
            "/auth/login",
            json={"email": "alice@alpha.test", "password": "StrongPass123!"},
        )
        assert login_resp.status_code == 200

        # Ensure verification tokens never appeared in logs
        logs_text = "\n".join(rec.getMessage() for rec in caplog.records)
        assert verify_token not in logs_text
        assert latest_token not in logs_text
        assert "StrongPass123!" not in logs_text
        assert "alice@alpha.test" not in logs_text


def test_admin_invitations_rbac_isolation_tampering_expiry_and_replay(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify admin-only invites, cross-company isolation, CSRF, role locking, expiry, and single-use."""
    caplog.set_level(logging.INFO)
    client, _, outbox_dir = _build_client(monkeypatch, tmp_path)

    with client:
        reg_a, _ = _register_and_verify(
            client,
            outbox_dir,
            name="Alice Admin",
            company_name="Alpha Corp",
            email="alice@alpha.test",
        )
        company_a_id = reg_a["user"]["company"]["id"]

        reg_b, _ = _register_and_verify(
            client,
            outbox_dir,
            name="Bob Admin",
            company_name="Beta Corp",
            email="bob@beta.test",
        )
        company_b_id = reg_b["user"]["company"]["id"]

        # Log in as Alpha Corp admin
        assert (
            client.post(
                "/auth/login",
                json={"email": "alice@alpha.test", "password": "StrongPass123!"},
            ).status_code
            == 200
        )
        csrf_a = _csrf_headers(client)

        # Missing CSRF rejected on invite create/delete
        assert (
            client.post(
                "/company/invitations",
                json={"email": "teammate@alpha.test", "role": "member"},
            ).status_code
            == 403
        )

        # Cross-company target rejected
        assert (
            client.post(
                f"/company/invitations?company_id={company_b_id}",
                json={"email": "teammate@alpha.test", "role": "member"},
                headers=csrf_a,
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/company/invitations",
                json={
                    "email": "teammate@alpha.test",
                    "role": "member",
                    "company_id": company_b_id,
                },
                headers=csrf_a,
            ).status_code
            == 403
        )

        # Unsupported role rejected
        assert (
            client.post(
                "/company/invitations",
                json={"email": "teammate@alpha.test", "role": "superadmin"},
                headers=csrf_a,
            ).status_code
            == 400
        )

        # Valid member invitation created; API does not expose token/link
        inv_resp = client.post(
            "/company/invitations",
            json={"email": "member@alpha.test", "role": "member"},
            headers=csrf_a,
        )
        assert inv_resp.status_code == 201
        inv_body = inv_resp.json()
        assert inv_body["invitation"]["company_id"] == company_a_id
        assert inv_body["invitation"]["role"] == "member"
        assert inv_body["invitation"]["status"] == "pending"
        assert "token" not in json.dumps(inv_body).lower()

        inv_id = inv_body["invitation"]["id"]
        list_resp = client.get("/company/invitations")
        assert list_resp.status_code == 200
        assert len(list_resp.json()["invitations"]) == 1
        assert "token" not in json.dumps(list_resp.json()).lower()

        invite_emails = [
            m for m in _read_outbox(outbox_dir) if m["to_email"] == "member@alpha.test"
        ]
        assert len(invite_emails) == 1
        invite_token = _extract_token(invite_emails[-1])

        # No public endpoint exposes dev outbox
        for probe in ("/dev_emails", "/auth/dev-emails", "/company/dev-emails"):
            assert client.get(probe).status_code in {401, 404}

        # Beta Corp admin cannot view or revoke Alpha Corp invitations
        beta_client = TestClient(client.app)
        assert (
            beta_client.post(
                "/auth/login",
                json={"email": "bob@beta.test", "password": "StrongPass123!"},
            ).status_code
            == 200
        )
        assert beta_client.get("/company/invitations").json()["invitations"] == []
        assert (
            beta_client.delete(
                f"/company/invitations/{inv_id}",
                headers=_csrf_headers(beta_client),
            ).status_code
            == 404
        )

        # Inviting an existing user in another company returns 409 safely
        assert (
            client.post(
                "/company/invitations",
                json={"email": "bob@beta.test", "role": "member"},
                headers=csrf_a,
            ).status_code
            == 409
        )

        # Log out Alice before public invite acceptance tests
        assert client.post("/auth/logout", headers=csrf_a).status_code == 200

        # Client-supplied role or company_id during acceptance is rejected (403)
        assert (
            client.post(
                "/auth/invitations/accept",
                json={
                    "token": invite_token,
                    "name": "Maya Member",
                    "password": "MemberPass123!",
                    "role": "admin",
                },
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/auth/invitations/accept",
                json={
                    "token": invite_token,
                    "name": "Maya Member",
                    "password": "MemberPass123!",
                    "company_id": company_b_id,
                },
            ).status_code
            == 403
        )

        # Tampered token rejected
        assert (
            client.post(
                "/auth/invitations/accept",
                json={
                    "token": invite_token + "tamper",
                    "name": "Maya Member",
                    "password": "MemberPass123!",
                },
            ).status_code
            == 400
        )

        # Valid acceptance creates verified member strictly inside Alpha Corp with role=member
        acc = client.post(
            "/auth/invitations/accept",
            json={
                "token": invite_token,
                "name": "Maya Member",
                "password": "MemberPass123!",
            },
        )
        assert acc.status_code == 201
        acc_user = acc.json()["user"]
        assert acc_user["role"] == "member"
        assert acc_user["company"]["id"] == company_a_id
        assert acc_user["email_verified"] is True

        # Single-use replay rejected
        assert (
            client.post(
                "/auth/invitations/accept",
                json={
                    "token": invite_token,
                    "name": "Maya Replay",
                    "password": "MemberPass123!",
                },
            ).status_code
            == 400
        )

        # Invited member logs in cleanly, accesses workspace, but cannot invite or edit settings
        member_login = client.post(
            "/auth/login",
            json={"email": "member@alpha.test", "password": "MemberPass123!"},
        )
        assert member_login.status_code == 200
        member_csrf = _csrf_headers(client)
        assert client.get("/experts").status_code == 200
        assert client.get(f"/experts?company_id={company_b_id}").status_code == 403
        assert client.get("/company/invitations").status_code == 403
        assert (
            client.post(
                "/company/invitations",
                json={"email": "x@alpha.test", "role": "member"},
                headers=member_csrf,
            ).status_code
            == 403
        )
        assert (
            client.patch(
                "/company/settings",
                json={"company_name": "Unauthorized"},
                headers=member_csrf,
            ).status_code
            == 403
        )

        # Revoked and expired invitations are rejected cleanly
        assert (
            client.post(
                "/auth/login",
                json={"email": "alice@alpha.test", "password": "StrongPass123!"},
            ).status_code
            == 200
        )
        csrf_a2 = _csrf_headers(client)
        rev_inv = client.post(
            "/company/invitations",
            json={"email": "revoked@alpha.test", "role": "admin"},
            headers=csrf_a2,
        )
        assert rev_inv.status_code == 201
        rev_id = rev_inv.json()["invitation"]["id"]
        rev_token = _extract_token(
            [m for m in _read_outbox(outbox_dir) if m["to_email"] == "revoked@alpha.test"][-1]
        )
        assert (
            client.delete(f"/company/invitations/{rev_id}", headers=csrf_a2).status_code
            == 200
        )
        anon_client = TestClient(client.app)
        assert (
            anon_client.post(
                "/auth/invitations/accept",
                json={
                    "token": rev_token,
                    "name": "Revoked Person",
                    "password": "MemberPass123!",
                },
            ).status_code
            == 400
        )

        # Expired invitation rejected
        exp_inv = client.post(
            "/company/invitations",
            json={"email": "expired@alpha.test", "role": "member"},
            headers=csrf_a2,
        )
        assert exp_inv.status_code == 201
        exp_id = exp_inv.json()["invitation"]["id"]
        exp_token = _extract_token(
            [m for m in _read_outbox(outbox_dir) if m["to_email"] == "expired@alpha.test"][-1]
        )
        with client.app.state.session_factory() as db:
            db_inv = db.get(Invitation, exp_id)
            assert db_inv is not None
            db_inv.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
            db.commit()
        assert (
            anon_client.post(
                "/auth/invitations/accept",
                json={
                    "token": exp_token,
                    "name": "Expired Person",
                    "password": "MemberPass123!",
                },
            ).status_code
            == 400
        )

        logs_text = "\n".join(rec.getMessage() for rec in caplog.records)
        assert invite_token not in logs_text
        assert rev_token not in logs_text
        assert "MemberPass123!" not in logs_text


def test_password_reset_revokes_active_sessions_and_prevents_enumeration(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify forgot/reset password non-enumeration, expiry, single-use, and session revocation."""
    caplog.set_level(logging.INFO)
    client, _, outbox_dir = _build_client(monkeypatch, tmp_path, max_attempts=3)

    with client:
        _register_and_verify(
            client,
            outbox_dir,
            name="Alice",
            company_name="Alpha Corp",
            email="alice@alpha.test",
            password="OldPassword123!",
        )

        # Maintain two active sessions before password reset
        session_a = TestClient(client.app)
        session_b = TestClient(client.app)
        assert (
            session_a.post(
                "/auth/login",
                json={"email": "alice@alpha.test", "password": "OldPassword123!"},
            ).status_code
            == 200
        )
        assert (
            session_b.post(
                "/auth/login",
                json={"email": "alice@alpha.test", "password": "OldPassword123!"},
            ).status_code
            == 200
        )
        assert session_a.get("/auth/me").status_code == 200
        assert session_b.get("/auth/me").status_code == 200

        # Non-enumeration on known vs unknown email
        fp_known = client.post(
            "/auth/forgot-password",
            json={"email": "alice@alpha.test"},
        )
        fp_unknown = client.post(
            "/auth/forgot-password",
            json={"email": "nobody@unknown.test"},
        )
        assert fp_known.status_code == 200
        assert fp_unknown.status_code == 200
        assert fp_known.json() == fp_unknown.json()
        assert "token" not in json.dumps(fp_known.json()).lower()

        reset_emails = [
            m
            for m in _read_outbox(outbox_dir)
            if m["category"] == "password_reset" and m["to_email"] == "alice@alpha.test"
        ]
        assert len(reset_emails) == 1
        reset_token = _extract_token(reset_emails[-1])

        # Tampered token rejected
        assert (
            client.post(
                "/auth/reset-password",
                json={"token": reset_token + "bad", "password": "NewPassword123!"},
            ).status_code
            == 400
        )

        # Expired token rejected via service clock check
        with client.app.state.session_factory() as db:
            with pytest.raises(Exception) as exc_info:
                reset_password_with_token(
                    db,
                    raw_token=reset_token,
                    password="NewPassword123!",
                    now_fn=lambda: datetime.now(timezone.utc) + timedelta(minutes=35),
                )
            assert exc_info.value.status_code == 400

        # Valid reset succeeds and revokes all active sessions + invalidates old password
        reset_ok = client.post(
            "/auth/reset-password",
            json={"token": reset_token, "password": "NewPassword123!"},
        )
        assert reset_ok.status_code == 200
        assert session_a.get("/auth/me").status_code == 401
        assert session_b.get("/auth/me").status_code == 401

        # Replay of reset token rejected
        assert (
            client.post(
                "/auth/reset-password",
                json={"token": reset_token, "password": "AnotherPassword123!"},
            ).status_code
            == 400
        )

        # Old password rejected, new password succeeds
        assert (
            client.post(
                "/auth/login",
                json={"email": "alice@alpha.test", "password": "OldPassword123!"},
            ).status_code
            == 401
        )
        new_login = client.post(
            "/auth/login",
            json={"email": "alice@alpha.test", "password": "NewPassword123!"},
        )
        assert new_login.status_code == 200

        # Verify hashed token only stored in DB (never raw token)
        with client.app.state.session_factory() as db:
            db_user = db.scalar(select(User).where(User.email == "alice@alpha.test"))
            assert db_user is not None
            tokens = db.scalars(
                select(AuthActionToken).where(AuthActionToken.user_id == db_user.id)
            ).all()
            assert all(t.token_hash != reset_token for t in tokens)

        logs_text = "\n".join(rec.getMessage() for rec in caplog.records)
        assert reset_token not in logs_text
        assert "OldPassword123!" not in logs_text
        assert "NewPassword123!" not in logs_text


def test_production_mode_refuses_disk_dev_outbox(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """In production mode, dev_outbox never writes plaintext tokens to disk."""
    client, _, outbox_dir = _build_client(
        monkeypatch,
        tmp_path,
        env="production",
        require_verification=False,
        base_url="https://testserver",
    )
    with client:
        reg = client.post(
            "/auth/register",
            json={
                "name": "Prod User",
                "company_name": "Prod Co",
                "email": "prod@example.com",
                "password": "ProdPassword123!",
            },
        )
        assert reg.status_code == 201
        assert _read_outbox(outbox_dir) == []


def test_smtp_configuration_loading_and_diagnostics(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify that SMTP configuration auto-activates when host is set and From header matches username."""
    from app.services.email_service import SmtpEmailProvider, build_email_service

    monkeypatch.setenv("MEMORA_SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("MEMORA_SMTP_PORT", "587")
    monkeypatch.setenv("MEMORA_SMTP_USERNAME", "admin@gmail.com")
    monkeypatch.setenv("MEMORA_SMTP_PASSWORD", "mock-16-char-pass")
    monkeypatch.delenv("MEMORA_EMAIL_MODE", raising=False)
    monkeypatch.delenv("MEMORA_EMAIL_FROM", raising=False)

    settings = load_settings(env_path=Path("__nonexistent__.env"))
    assert settings.email_mode == "smtp"
    assert settings.email_from == "admin@gmail.com"
    assert settings.smtp_host == "smtp.gmail.com"
    assert settings.smtp_port == 587

    svc = build_email_service(settings)
    assert svc.provider.mode == "smtp"
    assert isinstance(svc.provider, SmtpEmailProvider)
    svc.dispose()
