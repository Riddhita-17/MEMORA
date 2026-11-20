"""Password hashing and signed HttpOnly session cookie utilities."""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass
from urllib.parse import urlparse

import bcrypt
from fastapi import Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.config import Settings

logger = logging.getLogger(__name__)

SESSION_COOKIE_NAME = "memora_session"
CSRF_COOKIE_NAME = "memora_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"
SESSION_TTL_SECONDS = 8 * 60 * 60  # 8 hours
_SESSION_SALT = "memora.session.v1"
_CSRF_SALT = "memora.csrf.v1"
_MAX_BCRYPT_PASSWORD_BYTES = 72
_EPHEMERAL_DEV_SECRET: str | None = None


@dataclass(frozen=True)
class SessionClaims:
    """Verified server-side claims extracted from a signed session cookie."""

    user_id: int
    company_id: int
    session_version: int = 1


def resolve_session_secret(settings: Settings) -> str:
    """Return a validated signing key, failing safely if missing in production."""
    global _EPHEMERAL_DEV_SECRET

    settings.validate_runtime()
    if settings.session_secret_configured:
        return settings.secret_key.strip()

    if _EPHEMERAL_DEV_SECRET is None:
        _EPHEMERAL_DEV_SECRET = secrets.token_hex(32)
        logger.warning(
            "MEMORA_SECRET_KEY is not configured; using an ephemeral per-process "
            "session signing key for %s mode.",
            settings.env,
        )
    return _EPHEMERAL_DEV_SECRET


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt with a fresh per-password salt."""
    if not isinstance(password, str):
        raise ValueError("Password must be a string.")
    encoded = password.encode("utf-8")
    if not 8 <= len(encoded) <= _MAX_BCRYPT_PASSWORD_BYTES:
        raise ValueError("Password must be between 8 and 72 bytes.")
    hashed = bcrypt.hashpw(encoded, bcrypt.gensalt(rounds=12))
    return hashed.decode("utf-8")


def verify_password(plain_password: object, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash safely."""
    if not isinstance(plain_password, str) or not plain_password or not password_hash:
        return False
    encoded = plain_password.encode("utf-8")
    if len(encoded) > _MAX_BCRYPT_PASSWORD_BYTES:
        return False
    try:
        return bcrypt.checkpw(encoded, password_hash.encode("utf-8"))
    except ValueError:
        return False


def _serializer(secret_key: str, *, salt: str = _SESSION_SALT) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(secret_key=secret_key, salt=salt)


def sign_session_token(
    *,
    user_id: int,
    company_id: int,
    secret_key: str,
    session_version: int = 1,
) -> str:
    """Create a cryptographically signed session token carrying session_version."""
    return _serializer(secret_key).dumps(
        {"uid": user_id, "cid": company_id, "sv": session_version}
    )


def verify_session_token(
    token: str,
    *,
    secret_key: str,
    max_age: int = SESSION_TTL_SECONDS,
) -> SessionClaims | None:
    """Validate signature, expiry, and session_version claims of a session token."""
    if not token or not secret_key:
        return None
    try:
        payload = _serializer(secret_key).loads(token, max_age=max_age)
    except (SignatureExpired, BadSignature):
        return None

    if not isinstance(payload, dict):
        return None
    uid = payload.get("uid")
    cid = payload.get("cid")
    sv = payload.get("sv")
    if isinstance(uid, bool) or isinstance(cid, bool) or isinstance(sv, bool):
        return None
    if not isinstance(uid, int) or not isinstance(cid, int) or not isinstance(sv, int):
        return None
    if uid <= 0 or cid <= 0 or sv <= 0:
        return None
    return SessionClaims(user_id=uid, company_id=cid, session_version=sv)


def sign_csrf_token(
    *,
    user_id: int,
    session_version: int,
    secret_key: str,
) -> str:
    """Create a signed double-submit CSRF token bound to a user's active session_version."""
    return _serializer(secret_key, salt=_CSRF_SALT).dumps(
        {"uid": user_id, "sv": session_version, "n": secrets.token_hex(16)}
    )


def verify_csrf_token(
    cookie_token: str | None,
    header_token: str | None,
    *,
    secret_key: str,
    user_id: int,
    session_version: int,
    max_age: int = SESSION_TTL_SECONDS,
) -> bool:
    """Validate signed double-submit CSRF cookie + header pair for an active session."""
    if not cookie_token or not header_token or not secret_key:
        return False
    if not hmac.compare_digest(cookie_token, header_token):
        return False
    try:
        payload = _serializer(secret_key, salt=_CSRF_SALT).loads(
            cookie_token,
            max_age=max_age,
        )
    except (SignatureExpired, BadSignature):
        return False
    if not isinstance(payload, dict):
        return False
    uid = payload.get("uid")
    sv = payload.get("sv")
    nonce = payload.get("n")
    if isinstance(uid, bool) or isinstance(sv, bool):
        return False
    return (
        isinstance(uid, int)
        and isinstance(sv, int)
        and isinstance(nonce, str)
        and bool(nonce)
        and uid == user_id
        and sv == session_version
    )


def hash_one_time_token(raw_token: str | None) -> str:
    """Return a SHA-256 hex digest for single-use token database storage."""
    if not raw_token or not isinstance(raw_token, str):
        return ""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_one_time_token() -> tuple[str, str]:
    """Generate a cryptographically random URL-safe token and its SHA-256 hex digest."""
    raw_token = secrets.token_urlsafe(32)
    return raw_token, hash_one_time_token(raw_token)


def extract_origin(raw_url: str | None) -> str | None:
    """Extract normalized scheme://netloc origin from an Origin or Referer URL."""
    if not raw_url or not isinstance(raw_url, str):
        return None
    cleaned = raw_url.strip()
    if not cleaned or cleaned.lower() == "null":
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def build_trusted_origins(cors_origins: list[str], request_origin: str | None) -> set[str]:
    """Build normalized trusted origin set combining configured CORS origins and self origin."""
    trusted: set[str] = set()
    for candidate in cors_origins:
        origin = extract_origin(candidate)
        if origin is not None:
            trusted.add(origin)
    self_origin = extract_origin(request_origin)
    if self_origin is not None:
        trusted.add(self_origin)
    return trusted


def set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    """Attach the signed HttpOnly session cookie with configured lifetime and SameSite policy."""
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        samesite=settings.cookie_samesite,
        secure=settings.session_cookie_secure,
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    """Expire and remove the session cookie from the browser."""
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite=settings.cookie_samesite,
        secure=settings.session_cookie_secure,
    )


def set_csrf_cookie(response: Response, token: str, settings: Settings) -> None:
    """Attach a readable CSRF cookie paired with X-CSRF-Token checks."""
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=token,
        max_age=settings.session_ttl_seconds,
        httponly=False,
        samesite=settings.cookie_samesite,
        secure=settings.session_cookie_secure,
        path="/",
    )


def clear_csrf_cookie(response: Response, settings: Settings) -> None:
    """Expire and remove the CSRF cookie from the browser."""
    response.delete_cookie(
        key=CSRF_COOKIE_NAME,
        path="/",
        httponly=False,
        samesite=settings.cookie_samesite,
        secure=settings.session_cookie_secure,
    )
