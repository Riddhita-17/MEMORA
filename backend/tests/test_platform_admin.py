"""Comprehensive tests for MEMORA Platform-Level Super Admin Account and Authorization Scope.

Verifies:
1. tingareriddhita18@gmail.com is the designated platform owner account.
2. It has its own authentication identity, email verification, and session.
3. It is NOT attached to Company 4 as an ordinary company workspace user.
4. Platform-level authorization scope (/platform/*) is separate from company-level admin roles.
5. Platform Super Admin can manage companies, designate company administrators, and view platform stats.
6. Company admins are restricted to their own company and cannot access platform endpoints.
7. Existing Company 4 users continue logging in and operating normally.
8. Unauthorized role escalation and company spoofing are strictly blocked.
9. Tenant isolation is preserved.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, load_settings
from app.db.models import (
    Company,
    Document,
    Invitation,
    ROLE_ADMIN,
    ROLE_MEMBER,
    ROLE_SUPERADMIN,
    SCOPE_COMPANY,
    SCOPE_PLATFORM,
    User,
)
from app.db.session import create_db_engine, init_db
from app.main import create_app
from app.services.bootstrap_admin import (
    bootstrap_platform_admin,
    get_or_create_platform_company,
    resolve_main_company,
)
from app.services.security import (
    CSRF_HEADER_NAME,
    hash_password,
)

_TEST_SECRET = "platform-super-admin-test-secret-at-least-32-chars"
_TOKEN_RE = re.compile(r"\?token=([A-Za-z0-9_\-]+)")
_PLATFORM_EMAIL = "tingareriddhita18@gmail.com"


def _extract_token_from_outbox(outbox_dir: Path, recipient_email: str) -> str:
    """Read the latest notification email from dev_outbox and extract the one-time token."""
    matching_files = sorted(outbox_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in matching_files:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("to_email") == recipient_email.lower():
            body = payload.get("text_body", "")
            match = _TOKEN_RE.search(body)
            if match:
                return match.group(1)
    raise AssertionError(f"No token found in {outbox_dir} for recipient {recipient_email}")


def _build_test_harness(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    seed_data: bool = True,
) -> tuple[TestClient, Path, Path, Settings]:
    """Build an isolated FastAPI TestClient with temporary DB and outbox."""
    db_path = tmp_path / "platform_test_accounts.db"
    outbox_dir = tmp_path / "dev_emails"
    outbox_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("MEMORA_ENV", "development")
    monkeypatch.setenv("MEMORA_SECRET_KEY", _TEST_SECRET)
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_EMAIL_MODE", "dev_outbox")
    monkeypatch.setenv("MEMORA_EMAIL_DEV_DIR", str(outbox_dir))
    monkeypatch.setenv("MEMORA_REQUIRE_EMAIL_VERIFICATION", "true")
    monkeypatch.setenv("MEMORA_PLATFORM_ADMIN_EMAIL", _PLATFORM_EMAIL)

    settings = load_settings(env_path=Path("__nonexistent__.env"))

    engine = create_db_engine(db_path)
    init_db(engine)

    if seed_data:
        SessionLocal = sessionmaker(bind=engine)
        with SessionLocal() as db:
            c1 = Company(id=1, name="Memora")
            c2 = Company(id=2, name="DYP")
            c4 = Company(id=4, name="Memora")
            db.add_all([c1, c2, c4])
            db.flush()

            # Company 4 document
            doc = Document(
                id=1,
                doc_id="doc_test_policy_01",
                company_id=4,
                filename="sample memora.pdf",
                title="MEMORA Policy",
                content_type="application/pdf",
                sha256_hash="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                status="indexed",
            )
            db.add(doc)

            # Company 4 users
            comp4_admin = User(
                id=4,
                name="Riddhita Company Admin",
                email="riddhitatingare17@gmail.com",
                password_hash=hash_password("CompanyAdminPass123!"),
                role="admin",
                is_platform_admin=False,
                account_scope="company",
                company_id=4,
                session_version=1,
                email_verified=True,
            )
            comp4_member = User(
                id=5,
                name="Chirag",
                email="chirag12@gmail.com",
                password_hash=hash_password("MemberPass123!"),
                role="member",
                is_platform_admin=False,
                account_scope="company",
                company_id=4,
                session_version=1,
                email_verified=True,
            )
            db.add_all([comp4_admin, comp4_member])
            db.commit()
        engine.dispose()

    app = create_app(settings)
    client = TestClient(app, base_url="http://localhost:5173")
    return client, db_path, outbox_dir, settings


def test_platform_admin_settings_and_helpers():
    """Verify Settings recognizes tingareriddhita18@gmail.com as designated platform owner."""
    settings = load_settings(env_path=Path("__nonexistent__.env"))
    assert settings.platform_admin_email == _PLATFORM_EMAIL
    assert settings.is_platform_admin_email(_PLATFORM_EMAIL) is True
    assert settings.is_platform_admin_email("Tingareriddhita18@Gmail.Com") is True
    assert settings.is_platform_admin_email("riddhitatingare17@gmail.com") is False
    assert settings.is_platform_admin_email("someone@gmail.com") is False


def test_bootstrap_platform_admin_detaches_from_company_4(monkeypatch, tmp_path):
    """Verify that bootstrap detaches tingareriddhita18@gmail.com from Company 4 to dedicated platform workspace."""
    client, db_path, outbox_dir, settings = _build_test_harness(monkeypatch, tmp_path, seed_data=True)
    engine = create_db_engine(db_path)
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as db:
        # Pre-seed user 9 attached to company 4 (as in earlier implementation)
        user9 = User(
            id=9,
            name="Riddhita Tingare",
            email=_PLATFORM_EMAIL,
            password_hash=hash_password("MySecurePass123!"),
            role="admin",
            company_id=4,  # previously attached to company 4
            session_version=1,
            email_verified=True,
        )
        db.add(user9)
        db.commit()

        # Run bootstrap
        result = bootstrap_platform_admin(db, settings)
        assert result["status"] == "active"
        assert result["is_platform_admin"] is True
        assert result["account_scope"] == SCOPE_PLATFORM
        assert result["role"] == ROLE_SUPERADMIN

        # CRITICAL ASSERTION: tingareriddhita18@gmail.com must NOT be attached to Company 4
        updated = db.scalar(select(User).where(User.email == _PLATFORM_EMAIL))
        assert updated.company_id != 4
        assert updated.is_platform_admin is True
        assert updated.account_scope == SCOPE_PLATFORM
        assert updated.role == ROLE_SUPERADMIN

        # Verify Company 4 only has its original users (4 and 5)
        comp4_users = db.scalars(select(User).where(User.company_id == 4)).all()
        assert len(comp4_users) == 2
        comp4_emails = {u.email for u in comp4_users}
        assert comp4_emails == {"riddhitatingare17@gmail.com", "chirag12@gmail.com"}
        assert _PLATFORM_EMAIL not in comp4_emails
    engine.dispose()


def test_platform_super_admin_registration_and_email_verification(monkeypatch, tmp_path):
    """Verify registration of tingareriddhita18@gmail.com creates a platform-scoped account with genuine verification."""
    client, db_path, outbox_dir, settings = _build_test_harness(monkeypatch, tmp_path, seed_data=True)
    with client:
        # Register platform admin
        reg_resp = client.post(
            "/auth/register",
            json={
                "name": "Riddhita Platform Owner",
                "company_name": "MEMORA Platform",
                "email": _PLATFORM_EMAIL,
                "password": "SuperPlatformPass123!",
            },
        )
        assert reg_resp.status_code == 201
        data = reg_resp.json()
        assert data["user"]["email"] == _PLATFORM_EMAIL
        assert data["user"]["is_platform_admin"] is True
        assert data["user"]["account_scope"] == SCOPE_PLATFORM
        assert data["user"]["role"] == ROLE_SUPERADMIN
        assert data["user"]["company"]["id"] != 4  # NOT Company 4!

        # Cannot log in before verifying email
        login_fail = client.post(
            "/auth/login",
            json={"email": _PLATFORM_EMAIL, "password": "SuperPlatformPass123!"},
        )
        assert login_fail.status_code == 403

        # Verify email using genuine token
        token = _extract_token_from_outbox(outbox_dir, _PLATFORM_EMAIL)
        verify_resp = client.post("/auth/verify-email", json={"token": token})
        assert verify_resp.status_code == 200
        assert verify_resp.json()["user"]["email_verified"] is True

        # Login now succeeds
        login_ok = client.post(
            "/auth/login",
            json={"email": _PLATFORM_EMAIL, "password": "SuperPlatformPass123!"},
        )
        assert login_ok.status_code == 200
        user_info = login_ok.json()["user"]
        assert user_info["is_platform_admin"] is True
        assert user_info["account_scope"] == SCOPE_PLATFORM
        assert user_info["role"] == ROLE_SUPERADMIN


def test_platform_vs_company_authorization_scope(monkeypatch, tmp_path):
    """Verify that /platform/* endpoints are strictly accessible by platform admin and blocked for company admins."""
    client, db_path, outbox_dir, settings = _build_test_harness(monkeypatch, tmp_path, seed_data=True)
    with client:
        # 1. Company 4 admin logs in
        comp_login = client.post(
            "/auth/login",
            json={"email": "riddhitatingare17@gmail.com", "password": "CompanyAdminPass123!"},
        )
        assert comp_login.status_code == 200
        assert comp_login.json()["user"]["is_platform_admin"] is False
        assert comp_login.json()["user"]["account_scope"] == "company"
        comp_csrf = comp_login.json()["csrf_token"]

        # Company 4 admin attempts to access /platform/stats -> 403 Forbidden
        assert client.get("/platform/stats").status_code == 403
        assert client.get("/platform/companies").status_code == 403
        assert client.get("/platform/users").status_code == 403
        assert (
            client.post(
                "/platform/companies",
                headers={CSRF_HEADER_NAME: comp_csrf},
                json={"name": "Attacker Co"},
            ).status_code
            == 403
        )

        # Log out Company 4 admin and clear cookies
        client.post("/auth/logout", headers={CSRF_HEADER_NAME: comp_csrf})
        client.cookies.clear()

        # 2. Register and verify Platform Super Admin
        client.post(
            "/auth/register",
            json={
                "name": "Riddhita Platform Owner",
                "company_name": "MEMORA Platform",
                "email": _PLATFORM_EMAIL,
                "password": "SuperPlatformPass123!",
            },
        )
        token = _extract_token_from_outbox(outbox_dir, _PLATFORM_EMAIL)
        client.post("/auth/verify-email", json={"token": token})

        # Login Platform Super Admin
        plat_login = client.post(
            "/auth/login",
            json={"email": _PLATFORM_EMAIL, "password": "SuperPlatformPass123!"},
        )
        assert plat_login.status_code == 200
        assert plat_login.json()["user"]["is_platform_admin"] is True

        # Platform Super Admin CAN access /platform/* endpoints
        stats_resp = client.get("/platform/stats")
        assert stats_resp.status_code == 200
        assert stats_resp.json()["total_companies"] >= 3

        companies_resp = client.get("/platform/companies")
        assert companies_resp.status_code == 200
        assert len(companies_resp.json()["companies"]) >= 3

        users_resp = client.get("/platform/users")
        assert users_resp.status_code == 200
        assert len(users_resp.json()["users"]) >= 3


def test_platform_super_admin_manage_companies_and_designate_admins(monkeypatch, tmp_path):
    """Verify Platform Super Admin can create tenant companies and designate company administrators."""
    client, db_path, outbox_dir, settings = _build_test_harness(monkeypatch, tmp_path, seed_data=True)
    with client:
        # Register and login platform admin
        client.post(
            "/auth/register",
            json={
                "name": "Platform Owner",
                "company_name": "MEMORA Platform",
                "email": _PLATFORM_EMAIL,
                "password": "SuperPlatformPass123!",
            },
        )
        token = _extract_token_from_outbox(outbox_dir, _PLATFORM_EMAIL)
        client.post("/auth/verify-email", json={"token": token})
        login_res = client.post("/auth/login", json={"email": _PLATFORM_EMAIL, "password": "SuperPlatformPass123!"})
        plat_csrf = login_res.json()["csrf_token"]

        # Create a new tenant company workspace
        create_resp = client.post(
            "/platform/companies",
            headers={CSRF_HEADER_NAME: plat_csrf},
            json={"name": "New Enterprise Corp"},
        )
        assert create_resp.status_code == 201
        new_co_id = create_resp.json()["company"]["id"]

        # Designate Chirag (user 5 in company 4) as an administrator of Company 4
        desig_resp = client.post(
            f"/platform/companies/4/admins",
            headers={CSRF_HEADER_NAME: plat_csrf},
            json={"user_id": 5},
        )
        assert desig_resp.status_code == 200
        assert "administrator" in desig_resp.json()["message"].lower()

        # Check /platform/companies to verify the update
        comp_list = client.get("/platform/companies").json()["companies"]
        comp4_data = next(c for c in comp_list if c["id"] == 4)
        admin_emails = {a["email"] for a in comp4_data["administrators"]}
        assert "chirag12@gmail.com" in admin_emails
        assert "riddhitatingare17@gmail.com" in admin_emails


def test_existing_company_4_users_continue_normal_operation(monkeypatch, tmp_path):
    """Verify Company 4 admin and member can log in, access their company data, and operate normally."""
    client, db_path, outbox_dir, settings = _build_test_harness(monkeypatch, tmp_path, seed_data=True)
    with client:
        # Company 4 admin logs in
        login_resp = client.post(
            "/auth/login",
            json={"email": "riddhitatingare17@gmail.com", "password": "CompanyAdminPass123!"},
        )
        assert login_resp.status_code == 200
        user = login_resp.json()["user"]
        assert user["company"]["id"] == 4
        assert user["role"] == "admin"
        assert user["is_platform_admin"] is False
        assert user["account_scope"] == "company"

        # Company 4 admin can access company settings
        settings_resp = client.get("/company/settings")
        assert settings_resp.status_code == 200
        assert settings_resp.json()["company"]["id"] == 4

        # Company 4 admin can list company invitations
        inv_resp = client.get("/company/invitations")
        assert inv_resp.status_code == 200

        # Company 4 admin cannot access another company's settings (e.g. company 2)
        assert client.get("/company/settings?company_id=2").status_code == 403


def test_company_admin_cannot_invite_platform_admin_or_superadmin(monkeypatch, tmp_path):
    """Verify security guard prevents company admins from inviting someone with superadmin role or inviting the platform admin."""
    client, db_path, outbox_dir, settings = _build_test_harness(monkeypatch, tmp_path, seed_data=True)
    with client:
        login_resp = client.post(
            "/auth/login",
            json={"email": "riddhitatingare17@gmail.com", "password": "CompanyAdminPass123!"},
        )
        csrf_token = login_resp.json()["csrf_token"]

        # Attempt to invite with role="superadmin" -> 400 Bad Request
        inv_super = client.post(
            "/company/invitations",
            headers={CSRF_HEADER_NAME: csrf_token},
            json={"email": "hacker@example.com", "role": "superadmin"},
        )
        assert inv_super.status_code == 400
        assert "invalid role" in inv_super.json()["detail"].lower()

        # Attempt to invite the platform admin into company 4 -> 400 Bad Request
        inv_plat = client.post(
            "/company/invitations",
            headers={CSRF_HEADER_NAME: csrf_token},
            json={"email": _PLATFORM_EMAIL, "role": "member"},
        )
        assert inv_plat.status_code == 400
        assert "platform super admin" in inv_plat.json()["detail"].lower()
