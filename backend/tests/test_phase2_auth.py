"""Phase 2 tests for SQLite database schema, authentication, sessions, and isolation."""

from __future__ import annotations

import logging
import sqlite3
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app.config import load_settings
from app.db.models import Company, User
from app.db.session import create_db_engine, init_db
from app.main import create_app
from app.services.security import (
    CSRF_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    hash_password,
    sign_session_token,
    verify_password,
    verify_session_token,
)


def _csrf_headers(client: TestClient) -> dict[str, str]:
    token = client.cookies.get(CSRF_COOKIE_NAME) or ""
    return {"X-CSRF-Token": token} if token else {}

_DEV_SECRET = "dev-test-secret-key-at-least-32-chars-long"
_PROD_SECRET = "prod-test-secret-key-at-least-32-chars-long"


def _build_test_client(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    env: str = "development",
    secret_key: str = _DEV_SECRET,
    cookie_secure_env: str | None = None,
    base_url: str = "http://testserver",
) -> tuple[TestClient, Path]:
    """Create an isolated FastAPI TestClient backed by a fresh SQLite DB in tmp_path."""
    db_path = tmp_path / "memora_accounts.db"
    monkeypatch.setenv("MEMORA_ENV", env)
    monkeypatch.setenv("MEMORA_SECRET_KEY", secret_key)
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_EMAIL_DEV_DIR", str(tmp_path / "dev_emails"))
    monkeypatch.setenv("MEMORA_REQUIRE_EMAIL_VERIFICATION", "false")
    if env == "production":
        monkeypatch.setenv("MEMORA_FRONTEND_BASE_URL", "https://app.memora.example")
        monkeypatch.setenv("MEMORA_CORS_ORIGINS", "https://app.memora.example")
    if cookie_secure_env is None:
        monkeypatch.delenv("MEMORA_SESSION_COOKIE_SECURE", raising=False)
    else:
        monkeypatch.setenv("MEMORA_SESSION_COOKIE_SECURE", cookie_secure_env)

    settings = load_settings(env_path=Path("__nonexistent__.env"))
    app = create_app(settings=settings)
    return TestClient(app, base_url=base_url), db_path


def _register_account(
    client: TestClient,
    *,
    name: str,
    company_name: str,
    email: str,
    password: str = "StrongPass123!",
):
    return client.post(
        "/auth/register",
        json={
            "name": name,
            "company_name": company_name,
            "email": email,
            "password": password,
        },
    )


def test_sqlite_schema_foreign_keys_and_no_migrated_accounts(tmp_path: Path) -> None:
    """Verify SQLite Company/User schema, indexes, FK pragma, and empty initial state."""
    db_path = tmp_path / "fresh.db"
    engine = create_db_engine(db_path)
    try:
        init_db(engine)
        assert db_path.is_file()

        inspector = inspect(engine)
        table_names = set(inspector.get_table_names())
        assert {"company", "user"}.issubset(table_names)

        company_cols = {col["name"] for col in inspector.get_columns("company")}
        assert {"id", "name", "created_at"}.issubset(company_cols)

        user_cols = {col["name"] for col in inspector.get_columns("user")}
        assert {
            "id",
            "name",
            "email",
            "password_hash",
            "role",
            "company_id",
            "created_at",
        }.issubset(user_cols)

        fks = inspector.get_foreign_keys("user")
        assert any(
            fk["referred_table"] == "company"
            and fk["constrained_columns"] == ["company_id"]
            for fk in fks
        )

        with sqlite3.connect(db_path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM company").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM user").fetchone()[0] == 0

        with engine.connect() as conn:
            fk_enabled = conn.exec_driver_sql("PRAGMA foreign_keys").scalar_one()
            assert fk_enabled == 1
    finally:
        engine.dispose()


def test_password_hashing_and_verification_bcrypt() -> None:
    """Verify salted bcrypt hashing and safe rejection of invalid passwords/hashes."""
    hash1 = hash_password("SecurePass123!")
    hash2 = hash_password("SecurePass123!")
    assert hash1.startswith("$2")
    assert hash1 != hash2
    assert "SecurePass123!" not in hash1

    assert verify_password("SecurePass123!", hash1) is True
    assert verify_password("WrongPass123!", hash1) is False
    assert verify_password("", hash1) is False
    assert verify_password("x" * 73, hash1) is False
    assert verify_password("SecurePass123!", "not-a-valid-bcrypt-hash") is False

    with pytest.raises(ValueError):
        hash_password("short")
    with pytest.raises(ValueError):
        hash_password("x" * 73)


def test_register_validation_and_duplicate_email_handling(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Test input validation, duplicate email rejection, and non-auto-login registration."""
    client, db_path = _build_test_client(monkeypatch, tmp_path)
    with client:
        # Missing fields
        resp_empty = client.post("/auth/register", json={})
        assert resp_empty.status_code == 400
        assert "error" in resp_empty.json()

        # Malformed JSON
        resp_bad_json = client.post(
            "/auth/register",
            content=b"{not-json",
            headers={"Content-Type": "application/json"},
        )
        assert resp_bad_json.status_code == 422
        assert "error" in resp_bad_json.json()

        # Invalid email
        resp_bad_email = _register_account(
            client,
            name="Alice",
            company_name="Acme Corp",
            email="not-an-email",
        )
        assert resp_bad_email.status_code == 400
        assert resp_bad_email.json()["error"] == "Please enter a valid email address."

        # Overly long name
        resp_long_name = _register_account(
            client,
            name="A" * 121,
            company_name="Acme Corp",
            email="alice@acme.test",
        )
        assert resp_long_name.status_code == 400
        assert "error" in resp_long_name.json()

        # Password byte bounds (< 8 and > 72 UTF-8 bytes)
        resp_short_pw = _register_account(
            client,
            name="Alice",
            company_name="Acme Corp",
            email="alice@acme.test",
            password="1234567",
        )
        assert resp_short_pw.status_code == 400
        assert "error" in resp_short_pw.json()

        resp_long_pw = _register_account(
            client,
            name="Alice",
            company_name="Acme Corp",
            email="alice@acme.test",
            password="€" * 25,  # 75 UTF-8 bytes
        )
        assert resp_long_pw.status_code == 400
        assert "error" in resp_long_pw.json()

        # Reject client-supplied company_id during registration
        resp_forged_cid = client.post(
            "/auth/register",
            json={
                "name": "Alice",
                "company_name": "Acme Corp",
                "email": "forged@acme.test",
                "password": "StrongPass123!",
                "company_id": 999,
            },
        )
        assert resp_forged_cid.status_code == 403
        assert "error" in resp_forged_cid.json()

        # Valid registration (does NOT log in automatically)
        resp_ok = _register_account(
            client,
            name="Alice Admin",
            company_name="Acme Corp",
            email="  ALICE@Acme.Test ",
            password="StrongPass123!",
        )
        assert resp_ok.status_code == 201
        payload = resp_ok.json()
        assert payload["user"]["email"] == "alice@acme.test"
        assert payload["user"]["role"] == "admin"
        assert payload["user"]["company"]["name"] == "Acme Corp"
        assert "password_hash" not in payload["user"]
        assert "password" not in payload["user"]
        assert SESSION_COOKIE_NAME not in client.cookies

        # Duplicate email (case-insensitive)
        resp_dup = _register_account(
            client,
            name="Another Alice",
            company_name="Other Org",
            email="Alice@acme.test",
        )
        assert resp_dup.status_code == 409
        assert "already exists" in resp_dup.json()["error"].lower()

        # Confirm hashed password persisted in SQLite
        with sqlite3.connect(db_path) as conn:
            row = conn.execute(
                "SELECT email, password_hash FROM user WHERE email = ?",
                ("alice@acme.test",),
            ).fetchone()
            assert row is not None
            assert row[1].startswith("$2")
            assert row[1] != "StrongPass123!"


def test_login_me_logout_and_cookie_attributes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify login, /auth/me, logout, invalid credentials, and dev cookie flags."""
    client, _ = _build_test_client(monkeypatch, tmp_path, env="development")
    with client:
        assert client.get("/auth/me").status_code == 401

        assert (
            _register_account(
                client,
                name="Alice",
                company_name="Acme Corp",
                email="alice@acme.test",
                password="StrongPass123!",
            ).status_code
            == 201
        )

        # Invalid credentials cases
        for bad_payload in (
            {"email": "alice@acme.test", "password": "WrongPassword!"},
            {"email": "nobody@acme.test", "password": "StrongPass123!"},
            {"email": "alice@acme.test", "password": "x" * 73},
            {"email": "", "password": ""},
        ):
            bad_resp = client.post("/auth/login", json=bad_payload)
            assert bad_resp.status_code == 401
            assert bad_resp.json()["error"] == "Invalid email or password."

        # Valid login
        login_resp = client.post(
            "/auth/login",
            json={"email": "ALICE@acme.test", "password": "StrongPass123!"},
        )
        assert login_resp.status_code == 200
        assert login_resp.json()["user"]["email"] == "alice@acme.test"

        set_cookie_headers = login_resp.headers.get_list("set-cookie")
        session_headers = [h for h in set_cookie_headers if h.startswith(f"{SESSION_COOKIE_NAME}=")]
        assert len(session_headers) == 1
        cookie_attr = session_headers[0].lower()
        assert "httponly" in cookie_attr
        assert "samesite=lax" in cookie_attr
        assert f"max-age={SESSION_TTL_SECONDS}" in cookie_attr
        assert "; secure" not in cookie_attr

        # Session validation
        me_resp = client.get("/auth/me")
        assert me_resp.status_code == 200
        assert me_resp.json()["user"]["company"]["name"] == "Acme Corp"

        # Logout clears cookie and invalidates subsequent /auth/me calls
        logout_resp = client.post("/auth/logout", headers=_csrf_headers(client))
        assert logout_resp.status_code == 200
        assert client.get("/auth/me").status_code == 401


def test_production_cookie_secure_and_fail_safe_missing_secret(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify production requires a strong secret and enables Secure cookies by default."""
    db_path = tmp_path / "prod.db"
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_ENV", "production")
    monkeypatch.setenv("MEMORA_FRONTEND_BASE_URL", "https://app.memora.example")
    monkeypatch.setenv("MEMORA_CORS_ORIGINS", "https://app.memora.example")
    monkeypatch.setenv("MEMORA_REQUIRE_EMAIL_VERIFICATION", "false")
    monkeypatch.delenv("MEMORA_SESSION_COOKIE_SECURE", raising=False)

    for bad_secret in (
        "",
        "change-me-generate-a-long-random-hex-secret",
        "dev-only-change-this-before-deployment",
        "too-short-secret",
    ):
        monkeypatch.setenv("MEMORA_SECRET_KEY", bad_secret)
        bad_settings = load_settings(env_path=Path("__nonexistent__.env"))
        with pytest.raises(RuntimeError):
            create_app(settings=bad_settings)

    client, _ = _build_test_client(
        monkeypatch,
        tmp_path,
        env="production",
        secret_key=_PROD_SECRET,
        base_url="https://testserver",
    )
    with client:
        reg_resp = _register_account(
            client,
            name="Prod Admin",
            company_name="Prod Co",
            email="admin@prod.test",
            password="StrongPass123!",
        )
        assert reg_resp.status_code == 201

        login_resp = client.post(
            "/auth/login",
            json={"email": "admin@prod.test", "password": "StrongPass123!"},
        )
        assert login_resp.status_code == 200
        cookie_header = login_resp.headers.get_list("set-cookie")[0].lower()
        assert "httponly" in cookie_header
        assert "samesite=none" in cookie_header
        assert f"max-age={SESSION_TTL_SECONDS}" in cookie_header
        assert "; secure" in cookie_header

        # Works over HTTPS
        assert client.get("/auth/me").status_code == 200


def test_session_expiry_after_8_hours_and_tampered_cookie(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify tokens expire after 8 hours and tampered cookies are rejected."""
    base_time = int(time.time())
    monkeypatch.setattr("itsdangerous.timed.time.time", lambda: base_time)

    client, _ = _build_test_client(monkeypatch, tmp_path, secret_key=_DEV_SECRET)
    with client:
        assert (
            _register_account(
                client,
                name="Alice",
                company_name="Acme Corp",
                email="alice@acme.test",
            ).status_code
            == 201
        )
        login_resp = client.post(
            "/auth/login",
            json={"email": "alice@acme.test", "password": "StrongPass123!"},
        )
        assert login_resp.status_code == 200
        valid_token = client.cookies.get(SESSION_COOKIE_NAME)
        assert valid_token is not None

        # Within 8 hours: valid
        monkeypatch.setattr(
            "itsdangerous.timed.time.time",
            lambda: base_time + SESSION_TTL_SECONDS - 10,
        )
        assert client.get("/auth/me").status_code == 200

        # Beyond 8 hours: expired -> 401
        monkeypatch.setattr(
            "itsdangerous.timed.time.time",
            lambda: base_time + SESSION_TTL_SECONDS + 1,
        )
        expired_me = client.get("/auth/me")
        assert expired_me.status_code == 401
        assert expired_me.json()["error"] == "Authentication required."
        assert client.get("/company/settings").status_code == 401
        assert verify_session_token(valid_token, secret_key=_DEV_SECRET) is None

        # Restore clock and tamper cookie -> 401
        monkeypatch.setattr("itsdangerous.timed.time.time", lambda: base_time + 5)
        client.cookies.clear()
        client.cookies.set(SESSION_COOKIE_NAME, f"{valid_token}tampered")
        assert client.get("/auth/me").status_code == 401

        # Cross-key signed token -> rejected
        forged_token = sign_session_token(
            user_id=1,
            company_id=1,
            secret_key="wrong-signing-key-value",
        )
        client.cookies.set(SESSION_COOKIE_NAME, forged_token)
        assert client.get("/auth/me").status_code == 401


def test_company_settings_and_tenant_isolation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify /company/settings and strict company-level isolation across tenants."""
    client, db_path = _build_test_client(monkeypatch, tmp_path)
    with client:
        # Unauthenticated calls denied
        assert client.get("/company/settings").status_code == 401
        assert (
            client.patch(
                "/company/settings",
                json={"company_name": "X", "admin_name": "Y"},
            ).status_code
            == 401
        )
        assert client.get("/companies/1").status_code == 401

        reg_a = _register_account(
            client,
            name="Alice Alpha",
            company_name="Alpha Inc",
            email="alice@alpha.test",
        )
        reg_b = _register_account(
            client,
            name="Bob Beta",
            company_name="Beta LLC",
            email="bob@beta.test",
        )
        assert reg_a.status_code == 201
        assert reg_b.status_code == 201
        company_a_id = reg_a.json()["user"]["company"]["id"]
        company_b_id = reg_b.json()["user"]["company"]["id"]
        assert company_a_id != company_b_id

        # Sign in as Alice (Company A)
        assert (
            client.post(
                "/auth/login",
                json={"email": "alice@alpha.test", "password": "StrongPass123!"},
            ).status_code
            == 200
        )

        # Read own settings and own company route
        own_settings = client.get("/company/settings")
        assert own_settings.status_code == 200
        assert own_settings.json()["company"]["name"] == "Alpha Inc"
        assert client.get(f"/companies/{company_a_id}").status_code == 200

        # Validation failures on PATCH
        assert (
            client.patch(
                "/company/settings",
                json={"company_name": "   ", "admin_name": "Alice Alpha"},
                headers=_csrf_headers(client),
            ).status_code
            == 400
        )
        assert (
            client.patch(
                "/company/settings",
                json={"company_name": "A" * 161, "admin_name": "Alice Alpha"},
                headers=_csrf_headers(client),
            ).status_code
            == 400
        )

        # Valid update changes ONLY Company A
        patch_ok = client.patch(
            "/company/settings",
            json={"company_name": "Alpha Holdings", "admin_name": "Alice Renamed"},
            headers=_csrf_headers(client),
        )
        assert patch_ok.status_code == 200
        assert patch_ok.json()["user"]["name"] == "Alice Renamed"
        assert patch_ok.json()["user"]["company"]["name"] == "Alpha Holdings"

        # Cross-tenant isolation enforcement across path, query, header, and JSON body
        assert client.get(f"/companies/{company_b_id}").status_code == 403
        assert client.get(f"/company/settings?company_id={company_b_id}").status_code == 403
        assert (
            client.get(
                "/company/settings",
                headers={"X-Company-ID": str(company_b_id)},
            ).status_code
            == 403
        )
        forged_patch = client.patch(
            "/company/settings",
            json={
                "company_id": company_b_id,
                "company_name": "Hijacked Beta",
                "admin_name": "Attacker",
            },
            headers=_csrf_headers(client),
        )
        assert forged_patch.status_code == 403

        # Confirm Company B remained untouched in SQLite
        with sqlite3.connect(db_path) as conn:
            beta_name = conn.execute(
                "SELECT name FROM company WHERE id = ?",
                (company_b_id,),
            ).fetchone()[0]
            assert beta_name == "Beta LLC"


def test_no_secrets_or_passwords_in_logs_or_responses(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify passwords, signing keys, and API secrets never appear in logs or JSON."""
    secret_pw = "MyUltraSecretPassword!99"
    session_secret = "super-sensitive-session-signing-secret-32chars"
    groq_secret = "gsk_very_secret_groq_value_12345"
    neo4j_secret = "neo4j_very_secret_password_12345"

    monkeypatch.setenv("GROQ_API_KEY", groq_secret)
    monkeypatch.setenv("NEO4J_PASSWORD", neo4j_secret)

    client, _ = _build_test_client(monkeypatch, tmp_path, secret_key=session_secret)
    with caplog.at_level(logging.DEBUG), client:
        reg_resp = _register_account(
            client,
            name="Security Tester",
            company_name="SecOps Co",
            email="sec@secops.test",
            password=secret_pw,
        )
        login_resp = client.post(
            "/auth/login",
            json={"email": "sec@secops.test", "password": secret_pw},
        )
        bad_login = client.post(
            "/auth/login",
            json={"email": "sec@secops.test", "password": f"{secret_pw}-wrong"},
        )
        me_resp = client.get("/auth/me")
        health_resp = client.get("/health")
        settings_resp = client.patch(
            "/company/settings",
            json={"company_name": "SecOps Global", "admin_name": "Sec Lead"},
            headers=_csrf_headers(client),
        )
        malformed_resp = client.post(
            "/auth/login",
            content=f'{{"email": "sec@secops.test", "password": "{secret_pw}"'.encode(
                "utf-8"
            ),
            headers={"Content-Type": "application/json"},
        )

    combined_payloads = "\n".join(
        resp.text
        for resp in (
            reg_resp,
            login_resp,
            bad_login,
            me_resp,
            health_resp,
            settings_resp,
            malformed_resp,
        )
    )
    combined_logs = caplog.text

    for sensitive in (secret_pw, session_secret, groq_secret, neo4j_secret):
        assert sensitive not in combined_payloads
        assert sensitive not in combined_logs

    assert "$2b$" not in combined_payloads
    assert "password_hash" not in combined_payloads


def test_non_admin_member_forbidden_from_updating_company_settings(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify non-admin workspace members can read settings but cannot mutate them."""
    client, db_path = _build_test_client(monkeypatch, tmp_path)
    with client:
        reg_resp = _register_account(
            client,
            name="Workspace Admin",
            company_name="RoleGuard Co",
            email="admin@roleguard.test",
        )
        assert reg_resp.status_code == 201
        company_id = reg_resp.json()["user"]["company"]["id"]

        with sqlite3.connect(db_path) as conn:
            conn.execute(
                """
                INSERT INTO user (name, email, password_hash, role, company_id)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    "Standard Member",
                    "member@roleguard.test",
                    hash_password("MemberPass123!"),
                    "member",
                    company_id,
                ),
            )
            conn.commit()

        login_resp = client.post(
            "/auth/login",
            json={"email": "member@roleguard.test", "password": "MemberPass123!"},
        )
        assert login_resp.status_code == 200
        assert client.get("/company/settings").status_code == 200

        patch_resp = client.patch(
            "/company/settings",
            json={"company_name": "Unauthorized Rename", "admin_name": "Member"},
            headers=_csrf_headers(client),
        )
        assert patch_resp.status_code == 403
        assert "administrator role required" in patch_resp.json()["error"].lower()

        with sqlite3.connect(db_path) as conn:
            company_name = conn.execute(
                "SELECT name FROM company WHERE id = ?",
                (company_id,),
            ).fetchone()[0]
            assert company_name == "RoleGuard Co"
