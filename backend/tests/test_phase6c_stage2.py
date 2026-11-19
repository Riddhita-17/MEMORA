"""Automated verification suite for MEMORA Phase 6C – Stage 2: Deployment & Runtime Resilience."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.config import Settings, load_settings
from app.logging import (
    DevelopmentLogFormatter,
    JsonLogFormatter,
    configure_logging,
    request_id_var,
    sanitize_log_message,
    validate_or_generate_request_id,
)
from app.main import create_app
from app.services.rate_limit import (
    ActionRateLimiter,
    InMemoryRateLimitBackend,
    LoginRateLimiter,
    build_rate_limit_backend,
    resolve_client_ip,
)


@pytest.fixture
def base_settings(tmp_path: Path) -> Settings:
    """Fixture providing isolated Settings in development mode."""
    db_file = tmp_path / "test_accounts.db"
    return Settings(
        env="development",
        secret_key="dev-secret-key-for-testing-purposes-only",
        database_path=db_file,
        login_max_attempts=3,
        login_window_seconds=60,
        login_cooldown_seconds=30,
        trusted_proxies=["127.0.0.1", "::1", "10.0.0.1"],
    )


def test_request_id_generated_and_returned_in_header(base_settings: Settings) -> None:
    """Every API response must contain an X-Request-ID header."""
    app = create_app(settings=base_settings)
    client = TestClient(app)

    resp = client.get("/health")
    assert resp.status_code == 200
    req_id = resp.headers.get("X-Request-ID")
    assert req_id is not None
    assert len(req_id) >= 16
    # Valid hexadecimal uuid
    int(req_id, 16)


def test_request_id_custom_valid_preserved(base_settings: Settings) -> None:
    """A valid client-supplied or proxy-supplied X-Request-ID is preserved."""
    app = create_app(settings=base_settings)
    client = TestClient(app)

    custom_id = "trace-42_upstream-abc"
    resp = client.get("/health", headers={"X-Request-ID": custom_id})
    assert resp.status_code == 200
    assert resp.headers.get("X-Request-ID") == custom_id


def test_request_id_log_injection_sanitization() -> None:
    """Malicious or invalid request IDs must be rejected and replaced with safe UUIDs."""
    # CRLF header injection attempt
    crlf_input = "req-123\r\nInjected-Header: evil"
    sanitized = validate_or_generate_request_id(crlf_input)
    assert "\r" not in sanitized
    assert "\n" not in sanitized
    assert sanitized != crlf_input

    # Excessively long string (e.g. 200 chars)
    long_input = "a" * 200
    sanitized_long = validate_or_generate_request_id(long_input)
    assert len(sanitized_long) <= 64

    # Special characters / HTML / JSON breakouts
    broken_input = "<script>alert(1)</script>"
    sanitized_broken = validate_or_generate_request_id(broken_input)
    assert "<" not in sanitized_broken

    # None and empty
    assert validate_or_generate_request_id(None) is not None
    assert validate_or_generate_request_id("") is not None


def test_request_id_injected_into_structured_json_logs() -> None:
    """Production JSON logger outputs single-line JSON with request correlation and timestamps."""
    formatter = JsonLogFormatter()
    token = request_id_var.set("trace-json-999")
    try:
        record = logging.LogRecord(
            name="app.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=100,
            msg="User login attempted for %s",
            args=("admin@example.com",),
            exc_info=None,
        )
        record.request_id = request_id_var.get()
        formatted = formatter.format(record)
        parsed = json.loads(formatted)
        assert parsed["logger"] == "app.test"
        assert parsed["level"] == "INFO"
        assert parsed["request_id"] == "trace-json-999"
        assert "User login attempted for admin@example.com" in parsed["message"]
        assert "timestamp" in parsed
    finally:
        request_id_var.reset(token)


def test_development_log_format_human_readable() -> None:
    """Development formatter includes readable level, name, and request ID."""
    formatter = DevelopmentLogFormatter(
        fmt="%(asctime)s [%(levelname)s] [%(name)s] [%(request_id)s] %(message)s"
    )
    record = logging.LogRecord(
        name="app.dev",
        level=logging.WARNING,
        pathname=__file__,
        lineno=120,
        msg="Dev warning message",
        args=(),
        exc_info=None,
    )
    record.request_id = "dev-req-77"
    formatted = formatter.format(record)
    assert "[dev-req-77]" in formatted
    assert "[WARNING]" in formatted
    assert "Dev warning message" in formatted


def test_unhandled_500_exception_handler_sanitized(base_settings: Settings, caplog: pytest.LogCaptureFixture) -> None:
    """Unhandled exceptions return a safe generic 500 error with Reference ID and scrub secrets in logs."""
    app = create_app(settings=base_settings)

    # Attach an unhandled crashing test route
    @app.get("/test-crash")
    def crash_endpoint():
        raise RuntimeError("Unexpected failure: password=SuperSecretPassword123! token=secret-token-xyz")

    client = TestClient(app, raise_server_exceptions=False)
    with caplog.at_level(logging.ERROR):
        resp = client.get("/test-crash", headers={"X-Request-ID": "crash-req-001"})

    assert resp.status_code == 500
    data = resp.json()
    assert data["error"] == "Internal Server Error"
    assert "Reference ID: crash-req-001" in data["detail"]
    assert resp.headers.get("X-Request-ID") == "crash-req-001"

    # Verify no raw password or token was leaked into client response
    raw_response_text = resp.text
    assert "SuperSecretPassword123!" not in raw_response_text
    assert "secret-token-xyz" not in raw_response_text

    # Verify secret sanitization in logs
    log_text = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "SuperSecretPassword123!" not in log_text
    assert "secret-token-xyz" not in log_text
    assert "[REDACTED]" in log_text


def test_existing_4xx_handlers_preserve_request_id_and_status(base_settings: Settings) -> None:
    """FastAPI 401, 404, and 422 responses attach X-Request-ID and keep their payloads."""
    app = create_app(settings=base_settings)
    client = TestClient(app)

    # 404 not found
    r404 = client.get("/non-existent-route", headers={"X-Request-ID": "req-404"})
    assert r404.status_code == 404
    assert r404.headers.get("X-Request-ID") == "req-404"
    assert "error" in r404.json()

    # 401 unauthorized
    r401 = client.get("/company/settings", headers={"X-Request-ID": "req-401"})
    assert r401.status_code == 401
    assert r401.headers.get("X-Request-ID") == "req-401"
    assert "error" in r401.json()

    # 422 validation error
    r422 = client.post("/auth/login", json=123, headers={"X-Request-ID": "req-422"})
    assert r422.status_code == 422
    assert r422.headers.get("X-Request-ID") == "req-422"
    assert r422.json()["error"] == "Invalid request payload."


def test_rate_limiter_bounded_memory_and_cleanup() -> None:
    """InMemoryRateLimitBackend enforces max_buckets bound and prunes expired entries."""
    backend = InMemoryRateLimitBackend(max_buckets=5)

    # Add 10 buckets
    for i in range(10):
        backend.record_login_failure(
            acct_key=f"acct_{i}",
            ip_key=f"ip_{i}",
            max_acct=5,
            max_ip=10,
            cooldown_seconds=10,
            window_seconds=10,
            now=1000.0,
        )

    # Count must never exceed bounded capacity
    assert backend.bucket_count() <= 5

    # Advance time past cooldown and prune
    pruned = backend.cleanup_expired(now=2000.0)
    assert pruned >= 0
    assert backend.bucket_count() == 0


def test_proxy_ip_resolution_trusted_vs_untrusted_spoofing() -> None:
    """Trusted proxy IP extraction respects forwarded headers; untrusted clients cannot spoof."""
    trusted_proxies = ["127.0.0.1", "10.0.0.1", "::1"]

    # Case 1: Direct request from trusted proxy (Nginx at 10.0.0.1) forwarding genuine client IP
    resolved = resolve_client_ip(
        client_host="10.0.0.1",
        x_forwarded_for="203.0.113.195, 10.0.0.1",
        trusted_proxies=trusted_proxies,
    )
    assert resolved == "203.0.113.195"

    # Case 2: Untrusted direct client attempting to spoof X-Forwarded-For
    untrusted_resolved = resolve_client_ip(
        client_host="198.51.100.42",
        x_forwarded_for="1.2.3.4",
        trusted_proxies=trusted_proxies,
    )
    # Forwarded header MUST be ignored; direct IP retained
    assert untrusted_resolved == "198.51.100.42"

    # Case 3: No proxy headers or untrusted local client
    direct_resolved = resolve_client_ip(
        client_host="127.0.0.1",
        x_forwarded_for=None,
        trusted_proxies=trusted_proxies,
    )
    assert direct_resolved == "127.0.0.1"


def test_redis_backend_configuration_validation(tmp_path: Path) -> None:
    """When MEMORA_RATE_LIMIT_BACKEND='redis', validate_runtime fails if redis is not available."""
    settings = Settings(
        env="development",
        secret_key="dev-secret-key-for-testing",
        database_path=tmp_path / "accounts.db",
        rate_limit_backend="redis",
        redis_url="redis://localhost:6379/0",
    )
    with pytest.raises(RuntimeError) as exc_info:
        settings.validate_runtime()
    assert "redis" in str(exc_info.value).lower()


def test_nginx_configuration_and_spa_routing_directives() -> None:
    """Verify production Nginx template directives for SPA fallback, security headers, and proxying."""
    conf_path = Path(__file__).resolve().parents[2] / "deploy" / "nginx" / "memora.conf"
    assert conf_path.is_file()
    content = conf_path.read_text(encoding="utf-8")

    # SPA fallback directive
    assert "try_files $uri $uri/ /index.html;" in content
    # Reverse proxy upstream
    assert "proxy_pass http://memora_backend;" in content
    # Correlation ID forwarding
    assert "proxy_set_header X-Request-ID" in content
    # Security headers
    assert "X-Content-Type-Options" in content
    assert "X-Frame-Options" in content
    # Gzip enabled
    assert "gzip on;" in content


def test_docker_templates_security_and_non_root() -> None:
    """Verify Docker templates enforce non-root user, slim base, and volume mounts."""
    project_root = Path(__file__).resolve().parents[2]
    backend_dockerfile = project_root / "docker" / "Dockerfile.backend"
    frontend_dockerfile = project_root / "docker" / "Dockerfile.frontend"
    compose_file = project_root / "docker" / "docker-compose.prod.yml"

    assert backend_dockerfile.is_file()
    assert frontend_dockerfile.is_file()
    assert compose_file.is_file()

    # Backend Dockerfile safety checks
    backend_content = backend_dockerfile.read_text(encoding="utf-8")
    assert "python:3.11-slim" in backend_content
    assert "USER memora:memora" in backend_content
    assert "HEALTHCHECK" in backend_content
    assert ".env" not in backend_content

    # Frontend Dockerfile checks
    frontend_content = frontend_dockerfile.read_text(encoding="utf-8")
    assert "FROM node:20-alpine AS builder" in frontend_content
    assert "FROM nginx:1.27-alpine-slim" in frontend_content
    assert "VITE_API_URL=/api" in frontend_content

    # Docker Compose checks
    compose_content = compose_file.read_text(encoding="utf-8")
    assert "memora_sqlite_data:/app/instance" in compose_content
    assert "memora_model_data:/app/models" in compose_content
    assert "memora_corpus_data:/app/data" in compose_content
