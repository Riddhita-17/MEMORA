"""Phase 6A tests for authentication security hardening."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from app.config import load_settings
from app.db.models import User
from app.db.session import create_db_engine, init_db
from app.main import create_app
from app.services.auth_service import revoke_user_sessions
from app.services.rate_limit import LoginRateLimiter
from app.services.security import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    hash_password,
)


_TEST_SECRET = "phase6a-test-secret-key-at-least-32-chars"


def _build_client(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    max_attempts: int = 5,
    window_seconds: int = 300,
    cooldown_seconds: int = 60,
    time_fn=None,
) -> tuple[TestClient, Path]:
    db_path = tmp_path / "memora_accounts.db"
    monkeypatch.setenv("MEMORA_ENV", "development")
    monkeypatch.setenv("MEMORA_SECRET_KEY", _TEST_SECRET)
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_EMAIL_DEV_DIR", str(tmp_path / "dev_emails"))
    monkeypatch.setenv("MEMORA_REQUIRE_EMAIL_VERIFICATION", "false")
    monkeypatch.setenv("MEMORA_LOGIN_MAX_ATTEMPTS", str(max_attempts))
    monkeypatch.setenv("MEMORA_LOGIN_WINDOW_SECONDS", str(window_seconds))
    monkeypatch.setenv("MEMORA_LOGIN_COOLDOWN_SECONDS", str(cooldown_seconds))
    monkeypatch.delenv("MEMORA_SESSION_COOKIE_SECURE", raising=False)
    monkeypatch.delenv("MEMORA_CORS_ORIGINS", raising=False)

    settings = load_settings(env_path=Path("__nonexistent__.env"))
    app = create_app(settings=settings)
    if time_fn is not None:
        app.state.login_rate_limiter = LoginRateLimiter(
            max_attempts=max_attempts,
            window_seconds=window_seconds,
            cooldown_seconds=cooldown_seconds,
            time_fn=time_fn,
        )
    return TestClient(app), db_path


def _register(
    client: TestClient,
    *,
    name: str = "Alice",
    company_name: str = "Acme Corp",
    email: str = "alice@acme.example",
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


def _csrf_headers(client: TestClient) -> dict[str, str]:
    token = client.cookies.get(CSRF_COOKIE_NAME) or ""
    return {CSRF_HEADER_NAME: token} if token else {}


def test_login_rate_limiting_cooldown_recovery_and_spoof_resistance(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Failed logins trigger temporary cooldown and recover cleanly after cooldown expires."""
    clock = {"now": 1000.0}
    client, _ = _build_client(
        monkeypatch,
        tmp_path,
        max_attempts=3,
        window_seconds=300,
        cooldown_seconds=60,
        time_fn=lambda: clock["now"],
    )

    with client:
        assert _register(client).status_code == 201
        assert (
            client.post("/auth/logout", headers=_csrf_headers(client)).status_code
            == 200
        )

        # Two failures should not lock out; valid login clears failure state.
        for _ in range(2):
            resp = client.post(
                "/auth/login",
                json={"email": "alice@acme.example", "password": "WrongPassword1"},
            )
            assert resp.status_code == 401
            assert "password" in resp.json()["error"].lower()

        ok_resp = client.post(
            "/auth/login",
            json={"email": "alice@acme.example", "password": "StrongPass123!"},
        )
        assert ok_resp.status_code == 200
        assert (
            client.post("/auth/logout", headers=_csrf_headers(client)).status_code
            == 200
        )

        # Exhaust max_attempts (3) consecutive failures; even spoofing X-Forwarded-For fails.
        for idx in range(3):
            resp = client.post(
                "/auth/login",
                headers={"X-Forwarded-For": f"10.0.0.{idx + 10}"},
                json={"email": "alice@acme.example", "password": "WrongPassword1"},
            )
            assert resp.status_code == 401

        # Next attempt is blocked with 429 and Retry-After even with valid password or spoofed header.
        blocked = client.post(
            "/auth/login",
            headers={"X-Forwarded-For": "10.0.0.99"},
            json={"email": "alice@acme.example", "password": "StrongPass123!"},
        )
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) == 60
        body = blocked.json()
        assert body["error"] == body["detail"]
        assert "too many failed login attempts" in body["error"].lower()

        # Halfway through cooldown: still blocked with reduced Retry-After.
        clock["now"] += 30.0
        still_blocked = client.post(
            "/auth/login",
            json={"email": "alice@acme.example", "password": "StrongPass123!"},
        )
        assert still_blocked.status_code == 429
        assert int(still_blocked.headers["Retry-After"]) == 30

        # After cooldown elapses: legitimate login succeeds again.
        clock["now"] += 31.0
        recovered = client.post(
            "/auth/login",
            json={"email": "alice@acme.example", "password": "StrongPass123!"},
        )
        assert recovered.status_code == 200
        assert recovered.json()["user"]["email"] == "alice@acme.example"


def test_sqlite_legacy_migration_adds_session_version_and_preserves_users(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Upgrading a pre-6A database adds session_version=1 without losing existing accounts."""
    db_path = tmp_path / "legacy_accounts.db"
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE company (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name VARCHAR(255) NOT NULL UNIQUE,
                created_at DATETIME NOT NULL
            );
            CREATE TABLE user (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name VARCHAR(255) NOT NULL,
                email VARCHAR(255) NOT NULL UNIQUE,
                password_hash VARCHAR(255) NOT NULL,
                role VARCHAR(32) NOT NULL,
                company_id INTEGER NOT NULL REFERENCES company(id),
                created_at DATETIME NOT NULL
            );
            """
        )
        conn.execute(
            "INSERT INTO company (id, name, created_at) VALUES (1, 'LegacyCo', '2026-01-01 00:00:00')"
        )
        conn.execute(
            "INSERT INTO user (id, name, email, password_hash, role, company_id, created_at) "
            "VALUES (1, 'Legacy Admin', 'legacy@memora.test', ?, 'admin', 1, '2026-01-01 00:00:00')",
            (hash_password("LegacyPass123!"),),
        )
        conn.commit()
    finally:
        conn.close()

    engine = create_db_engine(db_path)
    try:
        init_db(engine)
        cols = {col["name"] for col in inspect(engine).get_columns("user")}
        assert "session_version" in cols
        with engine.connect() as sa_conn:
            sv = sa_conn.execute(
                text('SELECT session_version FROM "user" WHERE email = :email'),
                {"email": "legacy@memora.test"},
            ).scalar_one()
            assert sv == 1
    finally:
        engine.dispose()

    monkeypatch.setenv("MEMORA_ENV", "development")
    monkeypatch.setenv("MEMORA_SECRET_KEY", _TEST_SECRET)
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_EMAIL_DEV_DIR", str(tmp_path / "dev_emails"))
    monkeypatch.setenv("MEMORA_REQUIRE_EMAIL_VERIFICATION", "false")
    monkeypatch.delenv("MEMORA_SESSION_COOKIE_SECURE", raising=False)
    app = create_app(settings=load_settings(env_path=Path("__nonexistent__.env")))

    with TestClient(app) as client:
        login_resp = client.post(
            "/auth/login",
            json={"email": "legacy@memora.test", "password": "LegacyPass123!"},
        )
        assert login_resp.status_code == 200
        assert login_resp.json()["user"]["company"]["name"] == "LegacyCo"


def test_server_side_session_revocation_invalidates_captured_tokens(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Logout and manual revocation reject captured session cookies across protected endpoints."""
    client_a, db_path = _build_client(monkeypatch, tmp_path)

    with client_a:
        assert _register(client_a).status_code == 201
        login_a = client_a.post(
            "/auth/login",
            json={"email": "alice@acme.example", "password": "StrongPass123!"},
        )
        assert login_a.status_code == 200
        set_cookies = login_a.headers.get_list("set-cookie")
        session_cookie_hdr = next(
            h for h in set_cookies if h.startswith(f"{SESSION_COOKIE_NAME}=")
        )
        assert "httponly" in session_cookie_hdr.lower()
        assert "samesite=lax" in session_cookie_hdr.lower()
        assert f"max-age={SESSION_TTL_SECONDS}" in session_cookie_hdr.lower()

        captured_session_a = client_a.cookies.get(SESSION_COOKIE_NAME)
        captured_csrf_a = client_a.cookies.get(CSRF_COOKIE_NAME)
        assert captured_session_a
        assert captured_csrf_a

        # Second client logs in as the same user (session B).
        client_b = TestClient(client_a.app)
        login_b = client_b.post(
            "/auth/login",
            json={"email": "alice@acme.example", "password": "StrongPass123!"},
        )
        assert login_b.status_code == 200
        captured_session_b = client_b.cookies.get(SESSION_COOKIE_NAME)
        captured_csrf_b = client_b.cookies.get(CSRF_COOKIE_NAME)
        assert captured_session_b
        assert client_b.get("/auth/me").status_code == 200

        # Logout via client_a revokes server-side session_version.
        logout_resp = client_a.post(
            "/auth/logout",
            headers={CSRF_HEADER_NAME: captured_csrf_a},
        )
        assert logout_resp.status_code == 200

        # Replay of captured session A and session B must fail with 401.
        for replay_cookie, replay_csrf in (
            (captured_session_a, captured_csrf_a),
            (captured_session_b, captured_csrf_b),
        ):
            replay = TestClient(client_a.app)
            replay.cookies.set(SESSION_COOKIE_NAME, replay_cookie)
            replay.cookies.set(CSRF_COOKIE_NAME, replay_csrf)
            assert replay.get("/auth/me").status_code == 401
            assert replay.get("/experts").status_code == 401
            assert (
                replay.patch(
                    "/company/settings",
                    json={"name": "Hijacked"},
                    headers={CSRF_HEADER_NAME: replay_csrf},
                ).status_code
                == 401
            )
            assert (
                replay.post(
                    "/ask",
                    json={"question": "Who owns reliability?"},
                    headers={CSRF_HEADER_NAME: replay_csrf},
                ).status_code
                == 401
            )

        # Fresh login after revocation issues new version and succeeds.
        relogin = client_b.post(
            "/auth/login",
            json={"email": "alice@acme.example", "password": "StrongPass123!"},
        )
        assert relogin.status_code == 200
        assert client_b.get("/auth/me").status_code == 200

        # Administrative/programmatic revocation immediately invalidates active session too.
        with client_a.app.state.session_factory() as db:
            user = db.query(User).filter(User.email == "alice@acme.example").one()
            revoked_user = revoke_user_sessions(db, user)
            assert revoked_user.session_version == 3

        assert client_b.get("/auth/me").status_code == 401


def test_csrf_and_origin_protection_enforced_without_breaking_401(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Unsafe requests validate Origin/Referer and double-submit CSRF tokens while 401s remain 401."""
    client, _ = _build_client(monkeypatch, tmp_path)

    with client:
        # Unauthenticated requests without cookies keep returning 401.
        assert client.patch("/company/settings", json={"name": "Nope"}).status_code == 401
        assert client.post("/ask", json={"question": "Hello?"}).status_code == 401

        # Cross-origin unsafe requests are rejected with 403.
        evil_login = client.post(
            "/auth/login",
            headers={"Origin": "https://evil.example"},
            json={"email": "alice@acme.example", "password": "StrongPass123!"},
        )
        assert evil_login.status_code == 403
        assert "cross-origin" in evil_login.json()["error"].lower()

        evil_referer = client.post(
            "/auth/register",
            headers={"Referer": "https://evil.example/form.html"},
            json={
                "name": "Eve",
                "company_name": "EvilCo",
                "email": "eve@evil.example",
                "password": "StrongPass123!",
            },
        )
        assert evil_referer.status_code == 403

        # Trusted Origin registration + login succeeds and sets CSRF cookie + body token.
        reg_resp = client.post(
            "/auth/register",
            headers={"Origin": "http://localhost:5173"},
            json={
                "name": "Alice",
                "company_name": "Acme Corp",
                "email": "alice@acme.example",
                "password": "StrongPass123!",
            },
        )
        assert reg_resp.status_code == 201
        login_resp = client.post(
            "/auth/login",
            headers={"Origin": "http://localhost:5173"},
            json={
                "email": "alice@acme.example",
                "password": "StrongPass123!",
            },
        )
        assert login_resp.status_code == 200
        csrf_token = login_resp.json()["csrf_token"]
        assert csrf_token == client.cookies.get(CSRF_COOKIE_NAME)

        # Authenticated unsafe calls without X-CSRF-Token fail with 403.
        assert (
            client.patch(
                "/company/settings",
                headers={"Origin": "http://localhost:5173"},
                json={"name": "Acme Updated"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/ask",
                headers={"Origin": "http://localhost:5173"},
                json={"question": "Status?"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/auth/logout",
                headers={"Origin": "http://localhost:5173"},
            ).status_code
            == 403
        )

        # Mismatched/tampered X-CSRF-Token fails with 403.
        assert (
            client.patch(
                "/company/settings",
                headers={
                    "Origin": "http://localhost:5173",
                    CSRF_HEADER_NAME: "tampered-token",
                },
                json={"name": "Acme Updated"},
            ).status_code
            == 403
        )

        # Untrusted Origin even with valid CSRF token fails with 403.
        assert (
            client.patch(
                "/company/settings",
                headers={
                    "Origin": "https://attacker.local",
                    CSRF_HEADER_NAME: csrf_token,
                },
                json={"name": "Acme Updated"},
            ).status_code
            == 403
        )

        # Valid trusted Origin + matching X-CSRF-Token succeeds.
        ok_patch = client.patch(
            "/company/settings",
            headers={
                "Origin": "http://127.0.0.1:5173",
                CSRF_HEADER_NAME: csrf_token,
            },
            json={"company_name": "Acme Updated"},
        )
        assert ok_patch.status_code == 200, ok_patch.text
        assert ok_patch.json()["company"]["name"] == "Acme Updated"

        # GET /auth/csrf returns active token.
        csrf_get = client.get("/auth/csrf")
        assert csrf_get.status_code == 200
        assert csrf_get.json()["csrf_token"] == csrf_token

        # CORS preflight allows X-CSRF-Token on trusted origin and blocks untrusted origin.
        preflight_ok = client.options(
            "/company/settings",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "PATCH",
                "Access-Control-Request-Headers": "Content-Type, X-CSRF-Token",
            },
        )
        assert preflight_ok.status_code == 200
        assert (
            preflight_ok.headers.get("access-control-allow-origin")
            == "http://localhost:5173"
        )
        assert "x-csrf-token" in (
            preflight_ok.headers.get("access-control-allow-headers") or ""
        ).lower()

        preflight_bad = client.options(
            "/company/settings",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "PATCH",
            },
        )
        assert "access-control-allow-origin" not in {
            k.lower(): v for k, v in preflight_bad.headers.items()
        }
