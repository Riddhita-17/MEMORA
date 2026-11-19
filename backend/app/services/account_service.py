"""Workspace invitations, email verification, and password-reset domain logic."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import (
    ADMIN_ROLES,
    ALLOWED_INVITE_ROLES,
    AuthActionToken,
    Invitation,
    ROLE_ADMIN,
    ROLE_MAIN_ADMIN,
    ROLE_MEMBER,
    User,
    is_admin_role,
)
from app.services.email_service import EmailService
from app.services.rate_limit import ActionRateLimiter
from app.services.security import (
    generate_one_time_token,
    hash_one_time_token,
    hash_password,
)

logger = logging.getLogger(__name__)

ALLOWED_INVITE_ROLES = frozenset({"member", "admin"})
_PURPOSE_EMAIL_VERIFICATION = "email_verification"
_PURPOSE_PASSWORD_RESET = "password_reset"
_GENERIC_VERIFICATION_RESEND_MSG = (
    "If an unverified account matches that email, a new verification link has been sent."
)
_GENERIC_FORGOT_PASSWORD_MSG = (
    "If an account matches that email, a password reset link has been sent."
)


def _utcnow(now_fn: Callable[[], datetime] | None = None) -> datetime:
    current = now_fn() if now_fn is not None else datetime.now(timezone.utc)
    return _as_utc(current)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _normalize_email(raw_email: object) -> str:
    if not isinstance(raw_email, str):
        return ""
    return raw_email.strip().lower()


def _validate_password_length(password: object) -> str:
    if not isinstance(password, str) or not password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password is required.",
        )
    password_bytes = len(password.encode("utf-8"))
    if not 8 <= password_bytes <= 72:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be between 8 and 72 bytes.",
        )
    return password


def _invitation_status(invite: Invitation, *, now: datetime) -> str:
    if invite.accepted_at is not None:
        return "accepted"
    if invite.revoked_at is not None:
        return "revoked"
    if _as_utc(invite.expires_at) <= now:
        return "expired"
    return "pending"


def invitation_response(
    invite: Invitation,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Serialize Invitation safely without exposing tokens or hashes."""
    current = _as_utc(now) if now is not None else _utcnow()
    return {
        "id": invite.id,
        "company_id": invite.company_id,
        "email": invite.email,
        "role": invite.role,
        "status": _invitation_status(invite, now=current),
        "created_at": invite.created_at.isoformat() if invite.created_at else None,
        "expires_at": invite.expires_at.isoformat() if invite.expires_at else None,
        "accepted_at": invite.accepted_at.isoformat() if invite.accepted_at else None,
        "revoked_at": invite.revoked_at.isoformat() if invite.revoked_at else None,
    }


def _require_admin(user: User, message: str) -> None:
    if not is_admin_role(user.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=message,
        )


def create_company_invitation(
    db: Session,
    *,
    inviter: User,
    email: object,
    role: object,
    email_service: EmailService,
    settings: Settings,
    is_valid_email_fn: Callable[[str], bool],
    now_fn: Callable[[], datetime] | None = None,
) -> Invitation:
    """Create a company-scoped single-use invitation and dispatch invitation email."""
    _require_admin(inviter, "Administrator role required to invite team members.")

    clean_email = _normalize_email(email)
    if not is_valid_email_fn(clean_email):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please enter a valid email address.",
        )

    platform_admin_email = (
        getattr(settings, "platform_admin_email", None)
        or getattr(settings, "main_admin_email", "tingareriddhita18@gmail.com")
    ).strip().lower()

    if clean_email == platform_admin_email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The designated Platform Super Admin account cannot be invited as an ordinary company workspace user.",
        )

    clean_role = str(role or "").strip().lower()
    if clean_role not in ALLOWED_INVITE_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid role. Allowed roles are member and admin.",
        )

    existing_user = db.scalar(select(User).where(User.email == clean_email))
    if existing_user is not None:
        if existing_user.company_id == inviter.company_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This user is already a member of your workspace.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Unable to invite this email address.",
        )

    now = _utcnow(now_fn)
    raw_token, token_hash = generate_one_time_token()
    expires_at = now + timedelta(hours=settings.invite_ttl_hours)

    try:
        db.execute(
            update(Invitation)
            .where(
                Invitation.company_id == inviter.company_id,
                Invitation.email == clean_email,
                Invitation.accepted_at.is_(None),
                Invitation.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        invite = Invitation(
            company_id=inviter.company_id,
            invited_by_user_id=inviter.id,
            email=clean_email,
            role=clean_role,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        db.add(invite)
        db.commit()
        db.refresh(invite)
    except Exception as exc:
        db.rollback()
        logger.exception("Failed to create invitation company_id=%s", inviter.company_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not create invitation.",
        ) from exc

    email_service.send_invitation_email(
        to_email=clean_email,
        company_name=inviter.company.name,
        role=clean_role,
        token=raw_token,
    )
    logger.info(
        "Created workspace invitation invitation_id=%s company_id=%s role=%s",
        invite.id,
        inviter.company_id,
        clean_role,
    )
    return invite


def list_company_invitations(
    db: Session,
    *,
    admin_user: User,
    now_fn: Callable[[], datetime] | None = None,
) -> list[dict[str, Any]]:
    """Return company-scoped invitations for the authenticated admin."""
    _require_admin(admin_user, "Administrator role required to view invitations.")
    invites = db.scalars(
        select(Invitation)
        .where(Invitation.company_id == admin_user.company_id)
        .order_by(Invitation.id.desc())
    ).all()
    now = _utcnow(now_fn)
    return [invitation_response(inv, now=now) for inv in invites]


def revoke_company_invitation(
    db: Session,
    *,
    admin_user: User,
    invitation_id: int,
    settings: Settings | None = None,
    now_fn: Callable[[], datetime] | None = None,
) -> Invitation:
    """Revoke a pending invitation strictly within the admin's company."""
    _require_admin(admin_user, "Administrator role required to revoke invitations.")
    invite = db.scalar(
        select(Invitation).where(
            Invitation.id == invitation_id,
            Invitation.company_id == admin_user.company_id,
        )
    )
    if invite is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invitation not found.",
        )
    if invite.accepted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Accepted invitations cannot be revoked.",
        )
    main_admin_email = (
        settings.main_admin_email if settings else "tingareriddhita18@gmail.com"
    ).strip().lower()
    if (
        invite.email.strip().lower() == main_admin_email
        and (admin_user.email or "").strip().lower() != main_admin_email
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot revoke invitation for the designated Main Administrator.",
        )
    if invite.revoked_at is None:
        invite.revoked_at = _utcnow(now_fn)
        db.commit()
        db.refresh(invite)
        logger.info(
            "Revoked workspace invitation invitation_id=%s company_id=%s",
            invite.id,
            admin_user.company_id,
        )
    return invite


def accept_invitation(
    db: Session,
    *,
    raw_token: object,
    name: object,
    password: object,
    settings: Settings | None = None,
    now_fn: Callable[[], datetime] | None = None,
) -> User:
    """Validate single-use invitation token and create member inside invited company."""
    if not isinstance(raw_token, str) or not raw_token.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invitation link is invalid or has expired.",
        )
    clean_name = name.strip() if isinstance(name, str) else ""
    if not clean_name or len(clean_name) > 120:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please enter a valid full name (1-120 characters).",
        )
    clean_password = _validate_password_length(password)

    token_hash = hash_one_time_token(raw_token.strip())
    invite = db.scalar(select(Invitation).where(Invitation.token_hash == token_hash))
    now = _utcnow(now_fn)
    if (
        invite is None
        or invite.revoked_at is not None
        or invite.accepted_at is not None
        or _as_utc(invite.expires_at) <= now
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invitation link is invalid or has expired.",
        )

    existing_user = db.scalar(select(User).where(User.email == invite.email))
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account for this email already exists.",
        )

    assigned_role = invite.role if invite.role in ALLOWED_INVITE_ROLES else ROLE_MEMBER

    try:
        claim_result = db.execute(
            update(Invitation)
            .where(
                Invitation.id == invite.id,
                Invitation.accepted_at.is_(None),
                Invitation.revoked_at.is_(None),
            )
            .values(accepted_at=now)
        )
        if claim_result.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invitation link is invalid or has expired.",
            )

        user = User(
            name=clean_name,
            email=invite.email,
            password_hash=hash_password(clean_password),
            role=assigned_role,
            is_platform_admin=False,
            is_active=True,
            account_scope="company",
            platform_role=None,
            company_id=invite.company_id,
            session_version=1,
            email_verified=True,
            email_verified_at=now,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        logger.info(
            "Accepted workspace invitation invitation_id=%s user_id=%s company_id=%s role=%s",
            invite.id,
            user.id,
            user.company_id,
            user.role,
        )
        return user
    except HTTPException:
        raise
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account for this email already exists.",
        ) from exc
    except Exception as exc:
        db.rollback()
        logger.exception("Invitation acceptance failed invitation_id=%s", invite.id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not accept invitation.",
        ) from exc


def issue_email_verification_and_send(
    db: Session,
    *,
    user: User,
    email_service: EmailService,
    settings: Settings,
    now_fn: Callable[[], datetime] | None = None,
) -> None:
    """Create a single-use verification token (replacing older ones) and send email."""
    now = _utcnow(now_fn)
    raw_token, token_hash = generate_one_time_token()
    expires_at = now + timedelta(hours=settings.email_verify_ttl_hours)

    db.execute(
        update(AuthActionToken)
        .where(
            AuthActionToken.user_id == user.id,
            AuthActionToken.purpose == _PURPOSE_EMAIL_VERIFICATION,
            AuthActionToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    db.add(
        AuthActionToken(
            user_id=user.id,
            purpose=_PURPOSE_EMAIL_VERIFICATION,
            token_hash=token_hash,
            expires_at=expires_at,
        )
    )
    db.commit()

    email_service.send_verification_email(
        to_email=user.email,
        name=user.name,
        token=raw_token,
    )
    logger.info("Issued email verification token user_id=%s", user.id)


def verify_email_with_token(
    db: Session,
    *,
    raw_token: object,
    now_fn: Callable[[], datetime] | None = None,
) -> User:
    """Validate and consume a single-use email verification token."""
    if not isinstance(raw_token, str) or not raw_token.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification link is invalid or has expired.",
        )

    token_hash = hash_one_time_token(raw_token.strip())
    record = db.scalar(
        select(AuthActionToken).where(
            AuthActionToken.token_hash == token_hash,
            AuthActionToken.purpose == _PURPOSE_EMAIL_VERIFICATION,
        )
    )
    now = _utcnow(now_fn)
    if record is None or _as_utc(record.expires_at) <= now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification link is invalid or has expired.",
        )

    if record.used_at is not None:
        user = db.get(User, record.user_id)
        if user is not None and bool(user.email_verified):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This verification link has already been used. Your email is already verified. You may now log in.",
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This verification link has been replaced by a newer one. Please check your latest email or request a fresh link.",
        )

    claim = db.execute(
        update(AuthActionToken)
        .where(
            AuthActionToken.id == record.id,
            AuthActionToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    if claim.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification link is invalid or has expired.",
        )

    user = db.get(User, record.user_id)
    if user is None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification link is invalid or has expired.",
        )

    user.email_verified = True
    if user.email_verified_at is None:
        user.email_verified_at = now
    db.commit()
    db.refresh(user)
    logger.info("Verified user email user_id=%s company_id=%s", user.id, user.company_id)
    return user


def resend_verification_email(
    db: Session,
    *,
    email: object,
    client_ip: str,
    email_service: EmailService,
    settings: Settings,
    action_limiter: ActionRateLimiter | None = None,
    now_fn: Callable[[], datetime] | None = None,
) -> str:
    """Rate-limited, non-enumerating resend for unverified accounts."""
    clean_email = _normalize_email(email)
    if action_limiter is not None:
        wait = action_limiter.consume(
            action="resend_verify",
            email=clean_email,
            client_ip=client_ip,
        )
        if wait is not None:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please wait before trying again.",
                headers={"Retry-After": str(wait)},
            )

    if clean_email:
        user = db.scalar(select(User).where(User.email == clean_email))
        if user is not None and not bool(user.email_verified):
            issue_email_verification_and_send(
                db,
                user=user,
                email_service=email_service,
                settings=settings,
                now_fn=now_fn,
            )

    return _GENERIC_VERIFICATION_RESEND_MSG


def request_password_reset(
    db: Session,
    *,
    email: object,
    client_ip: str,
    email_service: EmailService,
    settings: Settings,
    action_limiter: ActionRateLimiter | None = None,
    now_fn: Callable[[], datetime] | None = None,
) -> str:
    """Rate-limited, non-enumerating password-reset request handler."""
    clean_email = _normalize_email(email)
    if action_limiter is not None:
        wait = action_limiter.consume(
            action="forgot_password",
            email=clean_email,
            client_ip=client_ip,
        )
        if wait is not None:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please wait before trying again.",
                headers={"Retry-After": str(wait)},
            )

    if clean_email:
        user = db.scalar(select(User).where(User.email == clean_email))
        if user is not None:
            now = _utcnow(now_fn)
            raw_token, token_hash = generate_one_time_token()
            expires_at = now + timedelta(minutes=settings.password_reset_ttl_minutes)

            db.execute(
                update(AuthActionToken)
                .where(
                    AuthActionToken.user_id == user.id,
                    AuthActionToken.purpose == _PURPOSE_PASSWORD_RESET,
                    AuthActionToken.used_at.is_(None),
                )
                .values(used_at=now)
            )
            db.add(
                AuthActionToken(
                    user_id=user.id,
                    purpose=_PURPOSE_PASSWORD_RESET,
                    token_hash=token_hash,
                    expires_at=expires_at,
                )
            )
            db.commit()

            email_service.send_password_reset_email(
                to_email=user.email,
                name=user.name,
                token=raw_token,
            )
            logger.info("Issued password reset token user_id=%s", user.id)

    return _GENERIC_FORGOT_PASSWORD_MSG


def reset_password_with_token(
    db: Session,
    *,
    raw_token: object,
    password: object,
    now_fn: Callable[[], datetime] | None = None,
) -> User:
    """Consume single-use reset token, update password hash, and revoke active sessions."""
    if not isinstance(raw_token, str) or not raw_token.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password reset link is invalid or has expired.",
        )
    clean_password = _validate_password_length(password)

    token_hash = hash_one_time_token(raw_token.strip())
    record = db.scalar(
        select(AuthActionToken).where(
            AuthActionToken.token_hash == token_hash,
            AuthActionToken.purpose == _PURPOSE_PASSWORD_RESET,
        )
    )
    now = _utcnow(now_fn)
    if record is None or _as_utc(record.expires_at) <= now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password reset link is invalid or has expired.",
        )

    if record.used_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This password reset link has already been used or was superseded by a newer one. Please request a fresh reset link.",
        )

    claim = db.execute(
        update(AuthActionToken)
        .where(
            AuthActionToken.id == record.id,
            AuthActionToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    if claim.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password reset link is invalid or has expired.",
        )

    user = db.get(User, record.user_id)
    if user is None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password reset link is invalid or has expired.",
        )

    user.password_hash = hash_password(clean_password)
    user.session_version = (user.session_version or 1) + 1
    if not user.email_verified:
        user.email_verified = True
        user.email_verified_at = now
    db.execute(
        update(AuthActionToken)
        .where(
            AuthActionToken.user_id == user.id,
            AuthActionToken.purpose == _PURPOSE_PASSWORD_RESET,
            AuthActionToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    db.commit()
    db.refresh(user)
    logger.info(
        "Reset password and revoked sessions user_id=%s session_version=%s",
        user.id,
        user.session_version,
    )
    return user


def list_company_users(
    db: Session,
    *,
    admin_user: User,
) -> list[dict[str, Any]]:
    """List members strictly belonging to the authenticated admin's company."""
    _require_admin(admin_user, "Administrator role required to view workspace members.")
    users = db.scalars(
        select(User)
        .where(User.company_id == admin_user.company_id)
        .order_by(User.id.asc())
    ).all()
    return [
        {
            "id": u.id,
            "name": u.name,
            "email": u.email,
            "role": u.role,
            "is_active": bool(getattr(u, "is_active", True)),
            "email_verified": bool(u.email_verified),
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in users
    ]


def deactivate_company_user(
    db: Session,
    *,
    admin_user: User,
    user_id: int,
) -> User:
    """Deactivate an employee and immediately invalidate all active sessions."""
    _require_admin(admin_user, "Administrator role required to manage employees.")
    if user_id == admin_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot deactivate your own administrator account.",
        )
    target_user = db.get(User, user_id)
    if target_user is None or target_user.company_id != admin_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee not found in your workspace.",
        )
    if bool(getattr(target_user, "is_platform_admin", False)) or getattr(target_user, "account_scope", None) == "platform":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot deactivate platform administrator.",
        )

    target_user.is_active = False
    target_user.session_version = (target_user.session_version or 1) + 1
    db.commit()
    db.refresh(target_user)
    logger.info(
        "Company admin user_id=%s deactivated employee user_id=%s company_id=%s",
        admin_user.id,
        target_user.id,
        admin_user.company_id,
    )
    return target_user


def activate_company_user(
    db: Session,
    *,
    admin_user: User,
    user_id: int,
) -> User:
    """Reactivate a previously deactivated employee."""
    _require_admin(admin_user, "Administrator role required to manage employees.")
    target_user = db.get(User, user_id)
    if target_user is None or target_user.company_id != admin_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee not found in your workspace.",
        )
    target_user.is_active = True
    db.commit()
    db.refresh(target_user)
    logger.info(
        "Company admin user_id=%s reactivated employee user_id=%s company_id=%s",
        admin_user.id,
        target_user.id,
        admin_user.company_id,
    )
    return target_user


def revoke_company_user_sessions(
    db: Session,
    *,
    admin_user: User,
    user_id: int,
) -> User:
    """Revoke all active sessions for an employee in the admin's company."""
    _require_admin(admin_user, "Administrator role required to revoke sessions.")
    target_user = db.get(User, user_id)
    if target_user is None or target_user.company_id != admin_user.company_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee not found in your workspace.",
        )
    target_user.session_version = (target_user.session_version or 1) + 1
    db.commit()
    db.refresh(target_user)
    logger.info(
        "Company admin user_id=%s revoked sessions for employee user_id=%s company_id=%s",
        admin_user.id,
        target_user.id,
        admin_user.company_id,
    )
    return target_user
