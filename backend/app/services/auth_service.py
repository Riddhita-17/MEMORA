"""Authentication, session resolution, and company-scoped business logic."""

from __future__ import annotations

import logging
import re
from typing import Any

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import (
    Company,
    ROLE_ADMIN,
    ROLE_MAIN_ADMIN,
    ROLE_SUPERADMIN,
    SCOPE_COMPANY,
    SCOPE_PLATFORM,
    User,
    is_admin_role,
)
from app.db.session import get_db
from app.services.bootstrap_admin import get_or_create_platform_company, resolve_main_company
from app.services.rate_limit import LoginRateLimiter
from app.services.security import (
    CSRF_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    hash_password,
    set_csrf_cookie,
    sign_csrf_token,
    sign_session_token,
    verify_csrf_token,
    verify_password,
    verify_session_token,
)

logger = logging.getLogger(__name__)

_EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_MAX_NAME_LEN = 120
_MAX_COMPANY_NAME_LEN = 160
_MAX_EMAIL_LEN = 254


def is_platform_admin_user(user: User, settings: Settings | None = None) -> bool:
    """Determine if user possesses platform-level super admin authorization scope."""
    if getattr(user, "is_platform_admin", False) is True:
        return True
    if getattr(user, "account_scope", SCOPE_COMPANY) == SCOPE_PLATFORM:
        return True
    if (user.role or "").strip().lower() in {ROLE_SUPERADMIN, "superadmin"}:
        return True
    target_email = (
        getattr(settings, "platform_admin_email", None)
        or getattr(settings, "main_admin_email", "tingareriddhita18@gmail.com")
        if settings
        else "tingareriddhita18@gmail.com"
    ).strip().lower()
    return (user.email or "").strip().lower() == target_email


def user_response(user: User, settings: Settings | None = None) -> dict[str, Any]:
    """Serialize a User record safely without exposing password hashes."""
    is_plat = is_platform_admin_user(user, settings=settings)
    scope = SCOPE_PLATFORM if is_plat else getattr(user, "account_scope", SCOPE_COMPANY)
    role_val = ROLE_SUPERADMIN if is_plat else (user.role or "member")

    company_data = None
    if scope == SCOPE_PLATFORM:
        company_data = {
            "id": user.company_id,
            "name": "MEMORA Platform",
            "scope": SCOPE_PLATFORM,
        }
    elif user.company is not None:
        company_data = {
            "id": user.company.id,
            "name": user.company.name,
            "scope": SCOPE_COMPANY,
        }
    else:
        company_data = {
            "id": user.company_id,
            "name": "",
            "scope": SCOPE_COMPANY,
        }

    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "role": role_val,
        "account_scope": scope,
        "is_platform_admin": is_plat,
        "is_active": bool(getattr(user, "is_active", True)),
        "platform_role": ROLE_SUPERADMIN if is_plat else getattr(user, "platform_role", None),
        "email_verified": bool(user.email_verified),
        "company": company_data,
    }


def company_response(company: Company) -> dict[str, Any]:
    """Serialize a Company record for settings responses."""
    return {
        "id": company.id,
        "name": company.name,
        "created_at": company.created_at.isoformat() if company.created_at else None,
    }


def _normalize_email(raw_email: object) -> str:
    if not isinstance(raw_email, str):
        return ""
    return raw_email.strip().lower()


def is_valid_email(email: str) -> bool:
    """Validate basic email address shape and length."""
    return bool(email and len(email) <= _MAX_EMAIL_LEN and _EMAIL_PATTERN.fullmatch(email))


_is_valid_email = is_valid_email


def register_company_and_admin(
    db: Session,
    *,
    name: object,
    company_name: object,
    email: object,
    password: object,
    settings: Settings | None = None,
) -> User:
    """Validate input and create an admin user (attaching to primary MEMORA workspace if Main Admin)."""
    clean_name = name.strip() if isinstance(name, str) else ""
    clean_company = company_name.strip() if isinstance(company_name, str) else ""
    clean_email = _normalize_email(email)

    if not all([clean_name, clean_company, clean_email]) or not isinstance(password, str) or not password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please complete all required fields.",
        )

    if len(clean_name) > _MAX_NAME_LEN or len(clean_company) > _MAX_COMPANY_NAME_LEN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Name or company name is too long.",
        )

    if not _is_valid_email(clean_email):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please enter a valid email address.",
        )

    password_bytes = len(password.encode("utf-8"))
    if not 8 <= password_bytes <= 72:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be between 8 and 72 bytes.",
        )

    existing = db.scalar(select(User).where(User.email == clean_email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Please log in.",
        )

    is_plat_admin = (
        settings.is_platform_admin_email(clean_email)
        if settings is not None
        else (clean_email == "tingareriddhita18@gmail.com")
    )

    try:
        if is_plat_admin:
            # Platform Super Admin is provisioned in the dedicated platform workspace, completely separate from Company 4
            platform_company = get_or_create_platform_company(db)
            user = User(
                name=clean_name,
                email=clean_email,
                password_hash=hash_password(password),
                role=ROLE_SUPERADMIN,
                is_platform_admin=True,
                is_active=True,
                account_scope=SCOPE_PLATFORM,
                platform_role=ROLE_SUPERADMIN,
                company_id=platform_company.id,
                session_version=1,
                email_verified=False,
                email_verified_at=None,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            logger.info("Registered designated Platform Super Admin in platform workspace id=%s user_id=%s", platform_company.id, user.id)
            return user
        else:
            # Regular registrations create a new isolated company workspace
            company = Company(name=clean_company)
            db.add(company)
            db.flush()

            user = User(
                name=clean_name,
                email=clean_email,
                password_hash=hash_password(password),
                role=ROLE_ADMIN,
                is_platform_admin=False,
                is_active=True,
                account_scope=SCOPE_COMPANY,
                platform_role=None,
                company_id=company.id,
                session_version=1,
                email_verified=False,
                email_verified_at=None,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            logger.info("Registered company_id=%s user_id=%s", company.id, user.id)
            return user
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Please log in.",
        ) from exc
    except Exception as exc:
        db.rollback()
        logger.exception("Company registration failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Registration failed. Please try again.",
        ) from exc


def authenticate_user(
    db: Session,
    *,
    email: object,
    password: object,
    client_ip: str = "unknown",
    rate_limiter: LoginRateLimiter | None = None,
    require_email_verification: bool = True,
) -> User:
    """Verify login credentials with brute-force cooldown and email verification."""
    clean_email = _normalize_email(email)
    if rate_limiter is not None:
        wait_seconds = rate_limiter.check_allowed(
            email=clean_email,
            client_ip=client_ip,
        )
        if wait_seconds is not None:
            logger.warning("Blocked rate-limited login attempt")
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Please wait before trying again.",
                headers={"Retry-After": str(wait_seconds)},
            )

    user = db.scalar(select(User).where(User.email == clean_email)) if clean_email else None

    if user is None or not verify_password(password, user.password_hash):
        logger.warning("Failed login attempt")
        if rate_limiter is not None:
            rate_limiter.record_failure(email=clean_email, client_ip=client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not bool(getattr(user, "is_active", True)):
        logger.warning(
            "Blocked login for deactivated user_id=%s company_id=%s",
            user.id,
            user.company_id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account has been deactivated. Please contact your company administrator.",
        )

    if require_email_verification and not bool(user.email_verified):
        logger.info(
            "Blocked unverified login user_id=%s company_id=%s",
            user.id,
            user.company_id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your email address before logging in.",
        )

    if rate_limiter is not None:
        rate_limiter.clear_success(email=clean_email, client_ip=client_ip)
    logger.info("User signed in user_id=%s company_id=%s", user.id, user.company_id)
    return user


def issue_session_for_user(request: Request, user: User) -> str:
    """Issue a signed session token for the authenticated user."""
    secret_key: str = request.app.state.session_secret
    return sign_session_token(
        user_id=user.id,
        company_id=user.company_id,
        secret_key=secret_key,
        session_version=user.session_version or 1,
    )


def issue_csrf_for_user(request: Request, user: User) -> str:
    """Issue a signed CSRF token bound to the user's current session_version."""
    secret_key: str = request.app.state.session_secret
    return sign_csrf_token(
        user_id=user.id,
        session_version=user.session_version or 1,
        secret_key=secret_key,
    )


def ensure_csrf_token_for_request(
    request: Request,
    response: Response,
    user: User,
) -> str:
    """Reuse a valid CSRF cookie token or issue and set a fresh CSRF cookie."""
    existing = request.cookies.get(CSRF_COOKIE_NAME)
    settings: Settings = request.app.state.settings
    secret_key: str = request.app.state.session_secret
    session_version = user.session_version or 1
    if existing and verify_csrf_token(
        existing,
        existing,
        secret_key=secret_key,
        user_id=user.id,
        session_version=session_version,
        max_age=settings.session_ttl_seconds,
    ):
        return existing

    token = issue_csrf_for_user(request, user)
    set_csrf_cookie(response, token, settings)
    return token


def revoke_user_sessions(db: Session, user: User) -> User:
    """Increment a user's session_version to invalidate all prior session tokens."""
    user.session_version = (user.session_version or 1) + 1
    db.commit()
    db.refresh(user)
    logger.info(
        "Revoked sessions user_id=%s session_version=%s",
        user.id,
        user.session_version,
    )
    return user


def revoke_session_from_request(request: Request, db: Session) -> bool:
    """Revoke server-side sessions for the active session cookie when valid."""
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        return False

    settings: Settings = request.app.state.settings
    secret_key: str = request.app.state.session_secret
    claims = verify_session_token(
        token,
        secret_key=secret_key,
        max_age=settings.session_ttl_seconds,
    )
    if claims is None:
        return False

    user = db.get(User, claims.user_id)
    if (
        user is None
        or user.company_id != claims.company_id
        or (user.session_version or 1) != claims.session_version
    ):
        return False

    revoke_user_sessions(db, user)
    return True


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    """FastAPI dependency resolving the current user from the signed HttpOnly cookie."""
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )

    settings: Settings = request.app.state.settings
    secret_key: str = request.app.state.session_secret
    claims = verify_session_token(
        token,
        secret_key=secret_key,
        max_age=settings.session_ttl_seconds,
    )
    if claims is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )

    user = db.get(User, claims.user_id)
    if (
        user is None
        or user.company is None
        or user.company_id != claims.company_id
        or (user.session_version or 1) != claims.session_version
        or not bool(getattr(user, "is_active", True))
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    return user


def require_platform_admin(
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> User:
    """FastAPI dependency requiring platform-level super admin authorization scope."""
    if not is_platform_admin_user(current_user, settings=settings):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Platform administrator authorization scope required.",
        )
    return current_user


def assert_company_scope(
    user: User,
    *,
    requested_company_id: object | None = None,
    header_company_id: str | None = None,
    query_company_id: str | None = None,
) -> None:
    """Reject attempts to target any company other than the authenticated user's company."""
    for candidate in (requested_company_id, header_company_id, query_company_id):
        if candidate is None:
            continue
        if isinstance(candidate, bool):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied for requested company.",
            )
        try:
            parsed = int(str(candidate).strip())
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied for requested company.",
            ) from exc
        if parsed != user.company_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied for requested company.",
            )


def update_company_settings(
    db: Session,
    *,
    user: User,
    company_name: object | None,
    admin_name: object | None,
) -> User:
    """Update the authenticated admin's own company name and display name."""
    if not is_admin_role(user.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator role required to update company settings.",
        )

    raw_company = user.company.name if company_name is None else company_name
    raw_admin = user.name if admin_name is None else admin_name

    if not isinstance(raw_company, str) or not isinstance(raw_admin, str):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Company name and administrator name must be text.",
        )

    clean_company = raw_company.strip()
    clean_admin = raw_admin.strip()
    if not clean_company or not clean_admin:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Company name and administrator name are required.",
        )

    if len(clean_company) > _MAX_COMPANY_NAME_LEN or len(clean_admin) > _MAX_NAME_LEN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Company name must be 160 characters or fewer and "
                "administrator name 120 characters or fewer."
            ),
        )

    try:
        user.company.name = clean_company
        user.name = clean_admin
        db.commit()
        db.refresh(user)
        logger.info("Updated settings company_id=%s user_id=%s", user.company_id, user.id)
        return user
    except Exception as exc:
        db.rollback()
        logger.exception("Company settings update failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not update company settings.",
        ) from exc
