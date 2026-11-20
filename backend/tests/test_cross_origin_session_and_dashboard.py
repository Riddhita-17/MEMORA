"""Comprehensive tests for cross-origin production session persistence, cookie attributes,

and dashboard API flows (e.g. Vercel frontend to Render backend).
"""

from __future__ import annotations

from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from app.main import create_app
from app.services.security import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME, SESSION_TTL_SECONDS


_PROD_SECRET = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
_VERCEL_FRONTEND = "https://memora-frontend-sandy.vercel.app"
_RENDER_BACKEND = "https://memora-backend-r27e.onrender.com"


def _build_test_client(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    cookie_samesite: str | None = None,
    cookie_secure: str | None = None,
) -> TestClient:
    db_path = tmp_path / "cross_origin_test.db"
    monkeypatch.setenv("MEMORA_ENV", "production")
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_SECRET_KEY", _PROD_SECRET)
    monkeypatch.setenv("MEMORA_FRONTEND_BASE_URL", _VERCEL_FRONTEND)
    monkeypatch.setenv("MEMORA_CORS_ORIGINS", _VERCEL_FRONTEND)
    monkeypatch.setenv("MEMORA_REQUIRE_EMAIL_VERIFICATION", "false")

    if cookie_samesite is not None:
        monkeypatch.setenv("MEMORA_COOKIE_SAMESITE", cookie_samesite)
    else:
        monkeypatch.delenv("MEMORA_COOKIE_SAMESITE", raising=False)

    if cookie_secure is not None:
        monkeypatch.setenv("MEMORA_SESSION_COOKIE_SECURE", cookie_secure)
    else:
        monkeypatch.delenv("MEMORA_SESSION_COOKIE_SECURE", raising=False)

    settings = load_settings(env_path=Path("__nonexistent__.env"))
    app = create_app(settings=settings)
    return TestClient(app, base_url=_RENDER_BACKEND)


def test_production_cross_origin_cookie_attributes_default_none_and_secure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify that in production, cookies default to SameSite=None and Secure=True."""
    client = _build_test_client(monkeypatch, tmp_path)
    with client:
        # Register user
        reg_resp = client.post(
            "/auth/register",
            json={
                "name": "Sarah Connor",
                "company_name": "Cyberdyne",
                "email": "sarah@cyberdyne.test",
                "password": "Password123!",
            },
            headers={"Origin": _VERCEL_FRONTEND},
        )
        assert reg_resp.status_code == 201

        # Login from Vercel frontend origin
        login_resp = client.post(
            "/auth/login",
            json={"email": "sarah@cyberdyne.test", "password": "Password123!"},
            headers={"Origin": _VERCEL_FRONTEND},
        )
        assert login_resp.status_code == 200
        data = login_resp.json()
        assert data["user"]["email"] == "sarah@cyberdyne.test"
        assert "csrf_token" in data

        # Check Set-Cookie headers
        raw_set_cookie = login_resp.headers.get_list("set-cookie")
        session_cookie_header = next(
            (h for h in raw_set_cookie if h.startswith(f"{SESSION_COOKIE_NAME}=")),
            None,
        )
        csrf_cookie_header = next(
            (h for h in raw_set_cookie if h.startswith(f"{CSRF_COOKIE_NAME}=")),
            None,
        )
        assert session_cookie_header is not None
        assert csrf_cookie_header is not None

        # Verify Session cookie attributes for cross-site browser delivery
        s_lower = session_cookie_header.lower()
        assert "httponly" in s_lower
        assert "samesite=none" in s_lower
        assert "; secure" in s_lower
        assert f"max-age={SESSION_TTL_SECONDS}" in s_lower

        # Verify CSRF cookie attributes
        c_lower = csrf_cookie_header.lower()
        assert "samesite=none" in c_lower
        assert "; secure" in c_lower


def test_complete_cross_origin_dashboard_flow(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Simulate complete flow: Register -> Login -> /auth/me -> Dashboard calls -> Logout."""
    client = _build_test_client(monkeypatch, tmp_path)
    with client:
        # 1. Unauthenticated /auth/me returns 401
        assert client.get("/auth/me", headers={"Origin": _VERCEL_FRONTEND}).status_code == 401

        # 2. Register & Login
        client.post(
            "/auth/register",
            json={
                "name": "John Connor",
                "company_name": "Resistance",
                "email": "john@resistance.test",
                "password": "ResistancePass123!",
            },
            headers={"Origin": _VERCEL_FRONTEND},
        )
        login_resp = client.post(
            "/auth/login",
            json={"email": "john@resistance.test", "password": "ResistancePass123!"},
            headers={"Origin": _VERCEL_FRONTEND},
        )
        assert login_resp.status_code == 200
        csrf_token = login_resp.json()["csrf_token"]

        # 3. Authenticated /auth/me succeeds with cross-site cookies
        me_resp = client.get("/auth/me", headers={"Origin": _VERCEL_FRONTEND})
        assert me_resp.status_code == 200
        assert me_resp.json()["user"]["name"] == "John Connor"

        # 4. Authenticated Dashboard calls succeed
        analytics_resp = client.get(
            "/company/analytics/summary?days=30",
            headers={"Origin": _VERCEL_FRONTEND},
        )
        assert analytics_resp.status_code == 200

        docs_resp = client.get(
            "/company/documents",
            headers={"Origin": _VERCEL_FRONTEND},
        )
        assert docs_resp.status_code == 200

        # 5. Unsafe Dashboard mutation with CSRF token succeeds
        csrf_cookie = client.cookies.get(CSRF_COOKIE_NAME)
        company_resp = client.patch(
            "/company/settings",
            json={"company_name": "Resistance HQ"},
            headers={
                "Origin": _VERCEL_FRONTEND,
                "X-CSRF-Token": csrf_token or csrf_cookie,
            },
        )
        assert company_resp.status_code == 200
        assert company_resp.json()["company"]["name"] == "Resistance HQ"

        # 6. Unsafe mutation without CSRF header is rejected with 403
        bad_csrf_resp = client.patch(
            "/company/settings",
            json={"company_name": "Attacker HQ"},
            headers={"Origin": _VERCEL_FRONTEND},
        )
        assert bad_csrf_resp.status_code == 403
        assert bad_csrf_resp.json()["error"] == "CSRF verification failed."

        # 7. Logout revokes session and clears cookies with SameSite=None
        logout_resp = client.post(
            "/auth/logout",
            headers={
                "Origin": _VERCEL_FRONTEND,
                "X-CSRF-Token": csrf_token or csrf_cookie,
            },
        )
        assert logout_resp.status_code == 200
        logout_cookies = logout_resp.headers.get_list("set-cookie")
        assert any("samesite=none" in c.lower() for c in logout_cookies)

        # 8. Subsequent /auth/me returns 401
        assert client.get("/auth/me", headers={"Origin": _VERCEL_FRONTEND}).status_code == 401


def test_cookie_samesite_explicit_override(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify that MEMORA_COOKIE_SAMESITE=lax can be explicitly configured."""
    client = _build_test_client(monkeypatch, tmp_path, cookie_samesite="lax")
    with client:
        client.post(
            "/auth/register",
            json={
                "name": "Kyle Reese",
                "company_name": "Resistance",
                "email": "kyle@resistance.test",
                "password": "Pass12345Reese!",
            },
        )
        login_resp = client.post(
            "/auth/login",
            json={"email": "kyle@resistance.test", "password": "Pass12345Reese!"},
        )
        assert login_resp.status_code == 200
        cookie_header = login_resp.headers.get_list("set-cookie")[0].lower()
        assert "samesite=lax" in cookie_header


def test_cors_origin_normalization_with_trailing_slash(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify trailing slashes in CORS origins and frontend base URL are normalized."""
    db_path = tmp_path / "cors_norm.db"
    monkeypatch.setenv("MEMORA_ENV", "production")
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_SECRET_KEY", _PROD_SECRET)
    monkeypatch.setenv("MEMORA_FRONTEND_BASE_URL", "https://memora-frontend-sandy.vercel.app/")
    monkeypatch.setenv("MEMORA_CORS_ORIGINS", "https://memora-frontend-sandy.vercel.app/, https://other.example.com/")
    monkeypatch.setenv("MEMORA_REQUIRE_EMAIL_VERIFICATION", "false")

    settings = load_settings(env_path=Path("__nonexistent__.env"))
    assert "https://memora-frontend-sandy.vercel.app" in settings.cors_origins
    assert "https://other.example.com" in settings.cors_origins
    assert not any(orig.endswith("/") for orig in settings.cors_origins)

    app = create_app(settings=settings)
    client = TestClient(app, base_url=_RENDER_BACKEND)
    with client:
        # Preflight from exact browser origin (no trailing slash) succeeds
        preflight = client.options(
            "/auth/login",
            headers={
                "Origin": "https://memora-frontend-sandy.vercel.app",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == "https://memora-frontend-sandy.vercel.app"
        assert preflight.headers.get("access-control-allow-credentials") == "true"
