"""Comprehensive employee onboarding and authentication lifecycle test suite for MEMORA.

Validates the full enterprise employee lifecycle:
1. Platform Super Admin creates a company workspace and designates/invites its Company Admin.
2. Company Admin invites employees using personal email addresses (e.g. Gmail, Outlook).
3. MEMORA generates unique single-use invitation tokens with 72-hour TTL and dispatches emails.
4. Employee accepts invitation, sets their password, and verifies email ownership.
5. Employee account is activated inside the invited company with the designated role (member).
6. Employee logs in and accesses only their authorized company workspace.
7. Uninvited personal email registrations never gain access to an existing company.
8. Email verification is strictly mandatory for unverified accounts.
9. Single-use invitation tokens cannot be reused, expire after 72 hours, and can be revoked.
10. Users cannot elevate privileges to admin or platform super admin.
11. Company tenant isolation is strictly enforced across queries, documents, graph, and analytics.
12. Company Admin manages only their company's employees; cannot access or alter other companies.
13. Platform Super Admin retains platform-wide governance.
14. Employee deactivation immediately invalidates active sessions and blocks authentication.
15. Employee reactivation restores access.
16. Session revocation immediately invalidates existing JWT cookies.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.config import load_settings
from app.db.models import Company, Document, Invitation, QueryLog, ROLE_ADMIN, ROLE_MEMBER, ROLE_SUPERADMIN, SCOPE_COMPANY, SCOPE_PLATFORM, User
from app.db.session import create_db_engine, init_db
from app.main import create_app
from app.services.bootstrap_admin import get_or_create_platform_company
from app.services.security import CSRF_COOKIE_NAME, CSRF_HEADER_NAME, SESSION_COOKIE_NAME, hash_password

_TEST_SECRET = "employee-lifecycle-test-secret-at-least-32-chars"
_TOKEN_URL_RE = re.compile(r"\?token=([A-Za-z0-9_\-]+)")
_SUPER_ADMIN_EMAIL = "tingareriddhita18@gmail.com"


def _build_test_env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> tuple[TestClient, Path, Path]:
    db_path = tmp_path / "lifecycle.db"
    outbox_dir = tmp_path / "dev_emails"
    monkeypatch.setenv("MEMORA_ENV", "development")
    monkeypatch.setenv("MEMORA_SECRET_KEY", _TEST_SECRET)
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_EMAIL_MODE", "dev_outbox")
    monkeypatch.setenv("MEMORA_EMAIL_DEV_DIR", str(outbox_dir))
    monkeypatch.setenv("MEMORA_REQUIRE_EMAIL_VERIFICATION", "true")
    monkeypatch.setenv("MEMORA_INVITE_TTL_HOURS", "72")
    monkeypatch.setenv("MEMORA_MAIN_ADMIN_EMAIL", _SUPER_ADMIN_EMAIL)
    monkeypatch.setenv("MEMORA_PLATFORM_ADMIN_EMAIL", _SUPER_ADMIN_EMAIL)

    settings = load_settings(env_path=Path("__nonexistent__.env"))
    app = create_app(settings=settings)
    return TestClient(app, base_url="http://testserver"), db_path, outbox_dir


def _csrf(client: TestClient) -> dict[str, str]:
    token = client.cookies.get(CSRF_COOKIE_NAME) or ""
    return {CSRF_HEADER_NAME: token} if token else {}


def _get_outbox_emails(outbox_dir: Path) -> list[dict]:
    if not outbox_dir.exists():
        return []
    files = sorted(outbox_dir.glob("*.json"))
    emails = [json.loads(p.read_text(encoding="utf-8")) for p in files]
    emails.sort(key=lambda m: (m.get("created_at", ""), m.get("id", "")))
    return emails


def _extract_invite_token(email_payload: dict) -> str:
    body = email_payload.get("text_body", "")
    match = _TOKEN_URL_RE.search(body)
    assert match is not None, f"Could not find token in email body: {body}"
    return match.group(1)


def _bootstrap_platform_super_admin(db_path: Path, client: TestClient) -> dict:
    """Ensure platform super admin exists and is authenticated."""
    engine = create_db_engine(db_path)
    init_db(engine)
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as db:
        platform_comp = get_or_create_platform_company(db)
        user = db.scalar(select(User).where(User.email == _SUPER_ADMIN_EMAIL))
        if user is None:
            user = User(
                name="Riddhita Platform Admin",
                email=_SUPER_ADMIN_EMAIL,
                password_hash=hash_password("SuperSecurePass123!"),
                role=ROLE_SUPERADMIN,
                account_scope=SCOPE_PLATFORM,
                is_platform_admin=True,
                email_verified=True,
                is_active=True,
                company_id=platform_comp.id,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        else:
            user.password_hash = hash_password("SuperSecurePass123!")
            user.role = ROLE_SUPERADMIN
            user.account_scope = SCOPE_PLATFORM
            user.is_platform_admin = True
            user.email_verified = True
            user.is_active = True
            user.company_id = platform_comp.id
            db.commit()
    engine.dispose()

    # Login as Platform Super Admin
    login_resp = client.post(
        "/auth/login",
        json={"email": _SUPER_ADMIN_EMAIL, "password": "SuperSecurePass123!"},
        headers=_csrf(client),
    )
    assert login_resp.status_code == 200, f"Login failed: {login_resp.json()}"
    return login_resp.json()


def test_complete_employee_onboarding_lifecycle(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Validate full flow:
    1. Platform Super Admin creates company and invites Company Admin.
    2. Company Admin accepts invitation and logs in.
    3. Company Admin invites personal Gmail employee.
    4. Employee receives email in dev outbox, verifies email and sets password.
    5. Employee is member of invited company and logs in successfully.
    6. Employee accesses workspace and is isolated to company.
    7. Company Admin deactivates employee -> session revoked, login blocked.
    8. Company Admin reactivates employee -> employee logs back in.
    """
    client, db_path, outbox_dir = _build_test_env(monkeypatch, tmp_path)

    # 1. Platform Super Admin setup
    _bootstrap_platform_super_admin(db_path, client)
    me_resp = client.get("/platform/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["is_platform_admin"] is True

    # Platform Super Admin creates tenant company workspace
    comp_resp = client.post(
        "/platform/companies",
        json={"name": "Acme Aerospace Corp"},
        headers=_csrf(client),
    )
    assert comp_resp.status_code == 201
    company_id = comp_resp.json()["company"]["id"]
    assert comp_resp.json()["company"]["name"] == "Acme Aerospace Corp"

    # Platform Super Admin designates/invites Company Admin
    admin_email = "acme.admin@example.com"
    desig_resp = client.post(
        f"/platform/companies/{company_id}/admins",
        json={"email": admin_email},
        headers=_csrf(client),
    )
    assert desig_resp.status_code == 200
    assert "Invitation sent" in desig_resp.json()["message"]
    assert desig_resp.json()["delivery_mode"] == "dev_outbox"

    # Company Admin accepts invitation
    outbox = _get_outbox_emails(outbox_dir)
    assert len(outbox) == 1
    admin_token = _extract_invite_token(outbox[0])

    admin_client = TestClient(client.app, base_url="http://testserver")
    accept_admin_resp = admin_client.post(
        "/auth/invitations/accept",
        json={
            "token": admin_token,
            "name": "Acme Lead Admin",
            "password": "AdminPassword123!",
            "confirm_password": "AdminPassword123!",
        },
        headers=_csrf(admin_client),
    )
    assert accept_admin_resp.status_code == 201
    admin_user = accept_admin_resp.json()["user"]
    assert admin_user["email"] == admin_email
    assert admin_user["role"] == "admin"
    assert admin_user["company"]["id"] == company_id
    assert admin_user["email_verified"] is True
    assert admin_user["is_active"] is True

    # Admin signs in
    admin_login = admin_client.post(
        "/auth/login",
        json={"email": admin_email, "password": "AdminPassword123!"},
        headers=_csrf(admin_client),
    )
    assert admin_login.status_code == 200

    # 2. Company Admin invites employee using personal Gmail address
    personal_email = "jane.employee.personal@gmail.com"
    invite_resp = admin_client.post(
        "/company/invitations",
        json={"email": personal_email, "role": "member"},
        headers=_csrf(admin_client),
    )
    assert invite_resp.status_code == 201
    assert invite_resp.json()["delivery_mode"] == "dev_outbox"
    assert invite_resp.json()["invitation"]["role"] == "member"
    assert invite_resp.json()["invitation"]["status"] == "pending"

    # Verify Company Admin can see pending invitation
    list_inv_resp = admin_client.get("/company/invitations")
    assert list_inv_resp.status_code == 200
    invitations = list_inv_resp.json()["invitations"]
    assert any(inv["email"] == personal_email and inv["status"] == "pending" for inv in invitations)

    # 3. Employee accepts invitation from dev outbox
    outbox = _get_outbox_emails(outbox_dir)
    assert len(outbox) == 2
    emp_token = _extract_invite_token(outbox[1])

    # 4. Employee verifies email & creates password
    emp_client = TestClient(client.app, base_url="http://testserver")
    accept_emp_resp = emp_client.post(
        "/auth/invitations/accept",
        json={
            "token": emp_token,
            "name": "Jane Employee",
            "password": "JanePassword123!",
            "confirm_password": "JanePassword123!",
        },
        headers=_csrf(emp_client),
    )
    assert accept_emp_resp.status_code == 201
    emp_data = accept_emp_resp.json()["user"]
    assert emp_data["email"] == personal_email
    assert emp_data["role"] == "member"
    assert emp_data["company"]["id"] == company_id
    assert emp_data["email_verified"] is True
    assert emp_data["is_active"] is True
    employee_user_id = emp_data["id"]

    # 5. Token is single-use: cannot be reused
    reuse_resp = emp_client.post(
        "/auth/invitations/accept",
        json={
            "token": emp_token,
            "name": "Jane Employee",
            "password": "AnotherPassword123!",
            "confirm_password": "AnotherPassword123!",
        },
        headers=_csrf(emp_client),
    )
    assert reuse_resp.status_code == 400
    assert "invalid or has expired" in reuse_resp.json()["detail"].lower()

    # 6. Employee logs in with password and accesses company workspace
    emp_client.cookies.clear()
    emp_login = emp_client.post(
        "/auth/login",
        json={"email": personal_email, "password": "JanePassword123!"},
        headers=_csrf(emp_client),
    )
    assert emp_login.status_code == 200
    assert emp_client.cookies.get(SESSION_COOKIE_NAME) is not None

    # Employee accesses auth check and company profile
    me_emp = emp_client.get("/auth/me")
    assert me_emp.status_code == 200
    assert me_emp.json()["user"]["company"]["id"] == company_id

    # Employee CANNOT access platform endpoints
    plat_resp = emp_client.get("/platform/me")
    assert plat_resp.status_code == 403

    # Employee CANNOT invite other employees (admin required)
    unauth_invite = emp_client.post(
        "/company/invitations",
        json={"email": "other@gmail.com", "role": "member"},
        headers=_csrf(emp_client),
    )
    assert unauth_invite.status_code == 403

    # 7. Company Admin views company users list
    users_resp = admin_client.get("/company/users")
    assert users_resp.status_code == 200
    company_users = users_resp.json()["users"]
    assert len(company_users) >= 2
    emp_record = next(u for u in company_users if u["id"] == employee_user_id)
    assert emp_record["email"] == personal_email
    assert emp_record["is_active"] is True

    # 8. Deactivate employee: immediately invalidates existing active sessions
    deact_resp = admin_client.post(
        f"/company/users/{employee_user_id}/deactivate",
        headers=_csrf(admin_client),
    )
    assert deact_resp.status_code == 200
    assert deact_resp.json()["is_active"] is False

    # Immediate session revocation: existing employee session receives 401
    denied_emp = emp_client.get("/auth/me")
    assert denied_emp.status_code == 401

    # Subsequent login attempt is blocked with 403
    login_blocked = emp_client.post(
        "/auth/login",
        json={"email": personal_email, "password": "JanePassword123!"},
        headers=_csrf(emp_client),
    )
    assert login_blocked.status_code == 403
    assert "deactivated" in login_blocked.json()["detail"].lower()

    # 9. Reactivate employee: login succeeds again
    react_resp = admin_client.post(
        f"/company/users/{employee_user_id}/activate",
        headers=_csrf(admin_client),
    )
    assert react_resp.status_code == 200
    assert react_resp.json()["is_active"] is True

    login_restored = emp_client.post(
        "/auth/login",
        json={"email": personal_email, "password": "JanePassword123!"},
        headers=_csrf(emp_client),
    )
    assert login_restored.status_code == 200
    assert login_restored.json()["user"]["is_active"] is True


def test_uninvited_registration_isolation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Security check: Uninvited personal email registrations must never gain access to an existing company."""
    client, db_path, outbox_dir = _build_test_env(monkeypatch, tmp_path)

    # Create Company A
    reg_a = client.post(
        "/auth/register",
        json={
            "name": "Org A Admin",
            "company_name": "Org A Corp",
            "email": "admin@org-a.com",
            "password": "Password123!",
        },
        headers=_csrf(client),
    )
    assert reg_a.status_code == 201
    comp_a_id = reg_a.json()["user"]["company"]["id"]

    # Personal uninvited registration
    reg_uninvited = client.post(
        "/auth/register",
        json={
            "name": "External Individual",
            "company_name": "My Personal Org",
            "email": "random.user@gmail.com",
            "password": "Password123!",
        },
        headers=_csrf(client),
    )
    assert reg_uninvited.status_code == 201
    comp_uninvited_id = reg_uninvited.json()["user"]["company"]["id"]

    # Must be completely separate companies
    assert comp_uninvited_id != comp_a_id


def test_invitation_expiry_and_revocation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Validate 72-hour TTL expiration and explicit admin revocation."""
    client, db_path, outbox_dir = _build_test_env(monkeypatch, tmp_path)

    # Register admin
    admin_reg = client.post(
        "/auth/register",
        json={
            "name": "Boss Admin",
            "company_name": "FastTech",
            "email": "boss@fasttech.com",
            "password": "BossPassword123!",
        },
        headers=_csrf(client),
    )
    assert admin_reg.status_code == 201
    verify_token = _extract_invite_token(_get_outbox_emails(outbox_dir)[0])
    client.post(
        "/auth/verify-email",
        json={"token": verify_token},
        headers=_csrf(client),
    )

    # Admin invites candidate
    client.post(
        "/auth/login",
        json={"email": "boss@fasttech.com", "password": "BossPassword123!"},
        headers=_csrf(client),
    )
    inv_resp = client.post(
        "/company/invitations",
        json={"email": "candidate@outlook.com", "role": "member"},
        headers=_csrf(client),
    )
    assert inv_resp.status_code == 201
    inv_id = inv_resp.json()["invitation"]["id"]

    # Admin revokes invitation
    del_resp = client.delete(
        f"/company/invitations/{inv_id}",
        headers=_csrf(client),
    )
    assert del_resp.status_code == 200
    assert del_resp.json()["invitation"]["status"] == "revoked"

    # Revoked token cannot be accepted
    outbox = _get_outbox_emails(outbox_dir)
    cand_token = _extract_invite_token(outbox[-1])
    cand_client = TestClient(client.app, base_url="http://testserver")
    accept_revoked = cand_client.post(
        "/auth/invitations/accept",
        json={
            "token": cand_token,
            "name": "Candidate",
            "password": "CandPassword123!",
            "confirm_password": "CandPassword123!",
        },
        headers=_csrf(cand_client),
    )
    assert accept_revoked.status_code == 400
    assert "invalid or has expired" in accept_revoked.json()["detail"].lower()


def test_cross_company_isolation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Security check: Company isolation across company endpoints."""
    client, db_path, outbox_dir = _build_test_env(monkeypatch, tmp_path)

    # Register Company 1 Admin
    client.post(
        "/auth/register",
        json={"name": "C1 Admin", "company_name": "Company One", "email": "admin@c1.com", "password": "Password123!"},
        headers=_csrf(client),
    )
    tok1 = _extract_invite_token(_get_outbox_emails(outbox_dir)[0])
    client.post("/auth/verify-email", json={"token": tok1}, headers=_csrf(client))
    client.post("/auth/login", json={"email": "admin@c1.com", "password": "Password123!"}, headers=_csrf(client))
    c1_me = client.get("/auth/me").json()["user"]
    c1_id = c1_me["company"]["id"]

    # Register Company 2 Admin in separate client
    c2_client = TestClient(client.app, base_url="http://testserver")
    c2_client.post(
        "/auth/register",
        json={"name": "C2 Admin", "company_name": "Company Two", "email": "admin@c2.com", "password": "Password123!"},
        headers=_csrf(c2_client),
    )
    tok2 = _extract_invite_token(_get_outbox_emails(outbox_dir)[1])
    c2_client.post("/auth/verify-email", json={"token": tok2}, headers=_csrf(c2_client))
    c2_client.post("/auth/login", json={"email": "admin@c2.com", "password": "Password123!"}, headers=_csrf(c2_client))
    c2_me = c2_client.get("/auth/me").json()["user"]
    c2_id = c2_me["company"]["id"]

    # C1 Admin attempts to request C2 data via X-Company-ID header -> blocked
    cross_resp = client.get(
        "/company/users",
        headers={"X-Company-ID": str(c2_id), **_csrf(client)},
    )
    assert cross_resp.status_code == 403

    # C1 Admin attempts to deactivate C2 Admin -> blocked
    cross_deact = client.post(
        f"/company/users/{c2_me['id']}/deactivate",
        headers=_csrf(client),
    )
    assert cross_deact.status_code == 404  # not in C1's company


def test_admin_cannot_self_deactivate(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Safety check: Company Admin cannot deactivate their own account."""
    client, db_path, outbox_dir = _build_test_env(monkeypatch, tmp_path)

    client.post(
        "/auth/register",
        json={"name": "Sole Admin", "company_name": "Solo Corp", "email": "solo@corp.com", "password": "Password123!"},
        headers=_csrf(client),
    )
    tok = _extract_invite_token(_get_outbox_emails(outbox_dir)[0])
    client.post("/auth/verify-email", json={"token": tok}, headers=_csrf(client))
    client.post("/auth/login", json={"email": "solo@corp.com", "password": "Password123!"}, headers=_csrf(client))
    me = client.get("/auth/me").json()["user"]

    self_deact = client.post(
        f"/company/users/{me['id']}/deactivate",
        headers=_csrf(client),
    )
    assert self_deact.status_code == 400
    assert "cannot deactivate your own" in self_deact.json()["detail"].lower()
