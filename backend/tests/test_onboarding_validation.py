"""End-to-end automated verification of MEMORA employee onboarding lifecycle.

Validates the 7 core requirements:
1. Company Admin opens Company Settings and views Workspace Team Members & Invitations.
2. Company Admin invites a personal Gmail address.
3. Backend creates authentic invitation token and dispatches email with /accept-invite link.
4. Invitation acceptance endpoint validates token, captures name/password, and activates account.
5. Employee receives correct company_id and member role (client cannot tamper with either).
6. Employee logs in, receives authenticated session, and is isolated to assigned company.
7. Company Admin deactivates employee (revoking active sessions and blocking login) and manages activation/sessions.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings, load_settings
from app.db.models import Company, Invitation, ROLE_ADMIN, ROLE_MEMBER, User
from app.main import create_app
from app.services.security import CSRF_COOKIE_NAME, CSRF_HEADER_NAME, SESSION_COOKIE_NAME

_TEST_SECRET = "onboarding-validation-secret-at-least-32-chars-long"
_TOKEN_URL_RE = re.compile(r"\?token=([A-Za-z0-9_\-]+)")


def _build_test_client(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> tuple[TestClient, Settings, Path]:
    db_path = tmp_path / "onboarding_validation.db"
    outbox_dir = tmp_path / "dev_emails"

    monkeypatch.setenv("MEMORA_ENV", "development")
    monkeypatch.setenv("MEMORA_SECRET_KEY", _TEST_SECRET)
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_EMAIL_MODE", "dev_outbox")
    monkeypatch.setenv("MEMORA_EMAIL_DEV_DIR", str(outbox_dir))
    monkeypatch.setenv("MEMORA_REQUIRE_EMAIL_VERIFICATION", "true")
    monkeypatch.setenv("MEMORA_RATE_LIMIT_BACKEND", "in_memory")
    monkeypatch.setenv("MEMORA_SESSION_COOKIE_SECURE", "false")
    monkeypatch.setenv("MEMORA_INVITE_TTL_HOURS", "72")
    monkeypatch.delenv("MEMORA_SMTP_HOST", raising=False)
    monkeypatch.delenv("MEMORA_SMTP_USERNAME", raising=False)
    monkeypatch.delenv("MEMORA_SMTP_PASSWORD", raising=False)

    settings = load_settings(env_path=Path("__nonexistent__.env"))
    app = create_app(settings=settings)
    client = TestClient(app, base_url="http://localhost:5173")
    return client, settings, outbox_dir


def _csrf(client: TestClient) -> dict[str, str]:
    token = client.cookies.get(CSRF_COOKIE_NAME) or ""
    return {CSRF_HEADER_NAME: token} if token else {}


def _get_emails(outbox_dir: Path) -> list[dict]:
    if not outbox_dir.exists():
        return []
    files = sorted(outbox_dir.glob("*.json"), key=lambda f: f.stat().st_mtime)
    emails = []
    for f in files:
        emails.append(json.loads(f.read_text(encoding="utf-8")))
    return emails


def _extract_token_from_body(body: str) -> str:
    match = _TOKEN_URL_RE.search(body)
    assert match is not None, f"Could not find ?token= in body: {body}"
    return match.group(1)


def test_seven_onboarding_checks(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Execute all 7 employee onboarding checks in one end-to-end integration scenario."""
    client, settings, outbox_dir = _build_test_client(monkeypatch, tmp_path)

    with client:
        # Step 0: Register and verify the Company Admin
        admin_email = "lead.admin@initech.test"
        reg_resp = client.post(
            "/auth/register",
            json={
                "name": "Bill Lumbergh",
                "company_name": "Initech Corp",
                "email": admin_email,
                "password": "AdminPassword123!",
            },
        )
        assert reg_resp.status_code == 201

        # Verify admin email
        emails = _get_emails(outbox_dir)
        assert len(emails) == 1
        verify_token = _extract_token_from_body(emails[0]["text_body"])
        verify_resp = client.post("/auth/verify-email", json={"token": verify_token})
        assert verify_resp.status_code == 200

        # Admin logs in
        login_resp = client.post(
            "/auth/login",
            json={"email": admin_email, "password": "AdminPassword123!"},
        )
        assert login_resp.status_code == 200
        admin_user = login_resp.json()["user"]
        company_id = admin_user["company"]["id"]
        assert admin_user["role"] == ROLE_ADMIN

        # CHECK 1: Can the Company Admin open Company Settings and find Workspace Team Members / Invitations?
        settings_resp = client.get("/company/settings")
        assert settings_resp.status_code == 200
        assert settings_resp.json()["company"]["id"] == company_id

        invites_resp = client.get("/company/invitations")
        assert invites_resp.status_code == 200
        assert "invitations" in invites_resp.json()
        assert isinstance(invites_resp.json()["invitations"], list)

        users_resp = client.get("/company/users")
        assert users_resp.status_code == 200
        assert "users" in users_resp.json()
        users_list = users_resp.json()["users"]
        assert len(users_list) == 1
        assert users_list[0]["email"] == admin_email

        # CHECK 2: Can they invite a personal Gmail address?
        personal_gmail = "peter.gibbons.personal@gmail.com"
        invite_resp = client.post(
            "/company/invitations",
            json={"email": personal_gmail, "role": "member"},
            headers=_csrf(client),
        )
        assert invite_resp.status_code == 201
        inv_data = invite_resp.json()["invitation"]
        assert inv_data["email"] == personal_gmail
        assert inv_data["role"] == "member"
        assert inv_data["status"] == "pending"

        # CHECK 3: Does the backend create a real invitation token and send the invitation?
        emails_after_invite = _get_emails(outbox_dir)
        assert len(emails_after_invite) == 2
        invite_email = emails_after_invite[1]
        assert invite_email["to_email"] == personal_gmail
        assert invite_email["category"] == "workspace_invitation"
        assert "/accept-invite?token=" in invite_email["text_body"]
        raw_invite_token = _extract_token_from_body(invite_email["text_body"])
        assert len(raw_invite_token) >= 20

        # Check database: real token hash exists in Invitation table with 72h expiry
        with client.app.state.session_factory() as db:
            db_invite = db.scalar(select(Invitation).where(Invitation.email == personal_gmail))
            assert db_invite is not None
            assert db_invite.company_id == company_id
            assert db_invite.accepted_at is None
            assert db_invite.revoked_at is None
            assert db_invite.token_hash is not None

        # CHECK 4: Does the invitation acceptance page work?
        emp_client = TestClient(client.app, base_url="http://localhost:5173")
        accept_resp = emp_client.post(
            "/auth/invitations/accept",
            json={
                "token": raw_invite_token,
                "name": "Peter Gibbons",
                "password": "PeterPassword123!",
            },
        )
        assert accept_resp.status_code == 201
        accept_user = accept_resp.json()["user"]
        assert accept_user["email"] == personal_gmail
        assert accept_user["name"] == "Peter Gibbons"
        assert accept_user["email_verified"] is True
        emp_user_id = accept_user["id"]

        # CHECK 5: Does the employee get the invited company ID and member role?
        assert accept_user["company"]["id"] == company_id
        assert accept_user["role"] == ROLE_MEMBER

        # Verify client cannot tamper with role or company on accept
        tamper_resp = emp_client.post(
            "/auth/invitations/accept",
            json={
                "token": raw_invite_token,
                "name": "Hacker",
                "password": "Password123!",
                "role": "admin",
                "company_id": 999,
            },
        )
        assert tamper_resp.status_code == 403

        # Token is single-use: second acceptance attempt is rejected
        reuse_resp = emp_client.post(
            "/auth/invitations/accept",
            json={
                "token": raw_invite_token,
                "name": "Peter Gibbons",
                "password": "PeterPassword123!",
            },
        )
        assert reuse_resp.status_code == 400

        # CHECK 6: Can the employee log in and access only their assigned company?
        emp_login = emp_client.post(
            "/auth/login",
            json={"email": personal_gmail, "password": "PeterPassword123!"},
        )
        assert emp_login.status_code == 200
        assert emp_login.json()["user"]["company"]["id"] == company_id
        assert emp_client.cookies.get(SESSION_COOKIE_NAME) is not None

        # Employee auth check
        me_resp = emp_client.get("/auth/me")
        assert me_resp.status_code == 200
        assert me_resp.json()["user"]["company"]["id"] == company_id
        assert me_resp.json()["user"]["role"] == "member"

        # Employee cannot access platform admin endpoints
        assert emp_client.get("/platform/me").status_code == 403
        assert emp_client.get("/platform/companies").status_code == 403

        # Employee cannot invite others (admin privilege required)
        emp_invite = emp_client.post(
            "/company/invitations",
            json={"email": "another@gmail.com", "role": "member"},
            headers=_csrf(emp_client),
        )
        assert emp_invite.status_code == 403

        # CHECK 7: Can the Company Admin deactivate the employee and revoke sessions?
        # Company Admin sees employee in team list
        roster_resp = client.get("/company/users")
        assert roster_resp.status_code == 200
        roster = roster_resp.json()["users"]
        assert any(u["id"] == emp_user_id and u["is_active"] is True for u in roster)

        # Deactivate employee
        deact_resp = client.post(
            f"/company/users/{emp_user_id}/deactivate",
            headers=_csrf(client),
        )
        assert deact_resp.status_code == 200
        assert deact_resp.json()["is_active"] is False

        # Existing employee session is immediately rejected
        assert emp_client.get("/auth/me").status_code == 401

        # Subsequent employee login is blocked
        blocked_login = emp_client.post(
            "/auth/login",
            json={"email": personal_gmail, "password": "PeterPassword123!"},
        )
        assert blocked_login.status_code == 403
        assert "deactivated" in blocked_login.json()["detail"].lower()

        # Admin reactivates employee
        react_resp = client.post(
            f"/company/users/{emp_user_id}/activate",
            headers=_csrf(client),
        )
        assert react_resp.status_code == 200
        assert react_resp.json()["is_active"] is True

        # Employee can log in again
        emp_relogin = emp_client.post(
            "/auth/login",
            json={"email": personal_gmail, "password": "PeterPassword123!"},
        )
        assert emp_relogin.status_code == 200

        # Admin can revoke sessions without deactivating
        revoke_sess_resp = client.post(
            f"/company/users/{emp_user_id}/revoke-sessions",
            headers=_csrf(client),
        )
        assert revoke_sess_resp.status_code == 200

        # Employee session was invalidated by session version bump
        assert emp_client.get("/auth/me").status_code == 401
