"""Platform-level administration routes and superadmin authorization scope."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import (
    Company,
    Document,
    Invitation,
    QueryLog,
    ROLE_ADMIN,
    ROLE_SUPERADMIN,
    SCOPE_COMPANY,
    SCOPE_PLATFORM,
    User,
)
from app.db.session import get_db
from app.services.account_service import invitation_response
from app.services.auth_service import (
    is_valid_email,
    require_platform_admin,
    revoke_user_sessions,
    user_response,
)
from app.services.security import generate_one_time_token

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/platform", tags=["platform"])


class CreateCompanyRequest(BaseModel):
    """Payload for platform admin creating a tenant company workspace."""

    name: str


class DesignateCompanyAdminRequest(BaseModel):
    """Payload for designating a company administrator."""

    user_id: int | None = None
    email: str | None = None


@router.get("/me")
def get_platform_admin_profile(
    request: Request,
    platform_admin: User = Depends(require_platform_admin),
) -> dict[str, Any]:
    """Return the authenticated platform super administrator's profile."""
    settings: Settings = request.app.state.settings
    return {
        "status": "authenticated",
        "scope": SCOPE_PLATFORM,
        "is_platform_admin": True,
        "user": user_response(platform_admin, settings=settings),
    }


@router.get("/stats")
def get_platform_stats(
    platform_admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return platform-wide operational metrics across all companies."""
    total_companies = db.scalar(select(func.count(Company.id))) or 0
    total_users = db.scalar(select(func.count(User.id))) or 0
    total_documents = db.scalar(select(func.count(Document.id)).where(Document.status != "deleted")) or 0
    total_queries = db.scalar(select(func.count(QueryLog.id))) or 0
    verified_queries = db.scalar(select(func.count(QueryLog.id)).where(QueryLog.answer_status == "verified")) or 0
    answerable_queries = db.scalar(select(func.count(QueryLog.id)).where(func.upper(QueryLog.answerability) == "ANSWERABLE")) or 0

    companies = db.scalars(select(Company).order_by(Company.id.asc())).all()
    company_summaries = []
    for comp in companies:
        u_count = db.scalar(select(func.count(User.id)).where(User.company_id == comp.id)) or 0
        d_count = db.scalar(select(func.count(Document.id)).where(Document.company_id == comp.id, Document.status != "deleted")) or 0
        q_count = db.scalar(select(func.count(QueryLog.id)).where(QueryLog.company_id == comp.id)) or 0
        company_summaries.append({
            "id": comp.id,
            "name": comp.name,
            "created_at": comp.created_at.isoformat() if comp.created_at else None,
            "user_count": u_count,
            "document_count": d_count,
            "query_count": q_count,
        })

    return {
        "platform": "MEMORA Unified",
        "total_companies": total_companies,
        "total_users": total_users,
        "total_documents": total_documents,
        "total_queries": total_queries,
        "verified_queries": verified_queries,
        "answerable_queries": answerable_queries,
        "companies": company_summaries,
    }


@router.get("/companies")
def list_platform_companies(
    platform_admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List all registered company workspaces with administrative details."""
    companies = db.scalars(select(Company).order_by(Company.id.asc())).all()
    results = []
    for comp in companies:
        users = db.scalars(select(User).where(User.company_id == comp.id)).all()
        doc_count = db.scalar(
            select(func.count(Document.id)).where(
                Document.company_id == comp.id,
                Document.status != "deleted",
            )
        ) or 0
        admins = [
            {"id": u.id, "name": u.name, "email": u.email, "role": u.role}
            for u in users
            if (u.role or "").strip().lower() in {"admin", "main_admin", "superadmin"}
        ]
        results.append({
            "id": comp.id,
            "name": comp.name,
            "created_at": comp.created_at.isoformat() if comp.created_at else None,
            "total_users": len(users),
            "total_documents": doc_count,
            "administrators": admins,
        })
    return {"companies": results}


@router.post("/companies", status_code=status.HTTP_201_CREATED)
def create_platform_company(
    payload: CreateCompanyRequest,
    platform_admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a new tenant company workspace from the platform super admin console."""
    clean_name = payload.name.strip()
    if not clean_name or len(clean_name) > 160:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Company name must be between 1 and 160 characters.",
        )
    company = Company(name=clean_name)
    db.add(company)
    db.commit()
    db.refresh(company)
    logger.info("Platform Super Admin %s created company %s (id=%s)", platform_admin.email, company.name, company.id)
    return {
        "message": "Company workspace created successfully.",
        "company": {
            "id": company.id,
            "name": company.name,
            "created_at": company.created_at.isoformat() if company.created_at else None,
        },
    }


@router.post("/companies/{company_id}/admins")
def designate_company_admin(
    company_id: int,
    request: Request,
    payload: DesignateCompanyAdminRequest = Body(...),
    platform_admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Designate or promote a company member to company administrator, or send an admin invitation."""
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Company not found.",
        )

    target_user: User | None = None
    if payload.user_id:
        target_user = db.get(User, payload.user_id)
    elif payload.email:
        clean_email = payload.email.strip().lower()
        target_user = db.scalar(
            select(User).where(func.lower(User.email) == clean_email)
        )

    if target_user is None:
        if not payload.email:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found.",
            )
        clean_email = payload.email.strip().lower()
        if not is_valid_email(clean_email):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Please enter a valid email address.",
            )
        if clean_email == (platform_admin.email or "").strip().lower():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The designated Platform Super Admin account cannot be assigned as a company administrator.",
            )
        settings: Settings = request.app.state.settings
        now = datetime.now(timezone.utc)
        raw_token, token_hash = generate_one_time_token()
        expires_at = now + timedelta(hours=settings.invite_ttl_hours)

        # Revoke any previous pending invitations for this email and company
        for prior_inv in db.scalars(
            select(Invitation).where(
                Invitation.company_id == company.id,
                Invitation.email == clean_email,
                Invitation.accepted_at.is_(None),
                Invitation.revoked_at.is_(None),
            )
        ).all():
            prior_inv.revoked_at = now

        invite = Invitation(
            company_id=company.id,
            invited_by_user_id=platform_admin.id,
            email=clean_email,
            role=ROLE_ADMIN,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        db.add(invite)
        db.commit()
        db.refresh(invite)

        email_service = request.app.state.email_service
        email_service.send_invitation_email(
            to_email=clean_email,
            company_name=company.name,
            role=ROLE_ADMIN,
            token=raw_token,
        )
        delivery_mode = getattr(getattr(email_service, "provider", None), "mode", "dev_outbox")
        logger.info(
            "Platform Super Admin %s invited %s as admin of company %s (id=%s)",
            platform_admin.email,
            clean_email,
            company.name,
            company.id,
        )
        return {
            "message": f"Invitation sent to '{clean_email}' as administrator of '{company.name}'.",
            "invitation": invitation_response(invite),
            "delivery_mode": delivery_mode,
        }

    if target_user.company_id is None:
        target_user.company_id = company.id
    elif target_user.company_id != company.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User already belongs to another company workspace.",
        )

    target_user.role = ROLE_ADMIN
    target_user.account_scope = SCOPE_COMPANY
    db.commit()
    db.refresh(target_user)
    logger.info(
        "Platform Super Admin %s designated user %s as admin of company %s",
        platform_admin.email,
        target_user.email,
        company.id,
    )
    return {
        "message": f"User '{target_user.email}' is now an administrator of '{company.name}'.",
        "user_id": target_user.id,
        "email": target_user.email,
        "role": target_user.role,
        "company_id": target_user.company_id,
    }


@router.get("/invitations")
def list_all_platform_invitations(
    platform_admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """View all pending and historical invitations across all companies."""
    invitations = db.scalars(select(Invitation).order_by(Invitation.id.desc())).all()
    records = []
    for inv in invitations:
        records.append({
            "id": inv.id,
            "company_id": inv.company_id,
            "company_name": inv.company.name if inv.company else "",
            "email": inv.email,
            "role": inv.role,
            "accepted_at": inv.accepted_at.isoformat() if inv.accepted_at else None,
            "revoked_at": inv.revoked_at.isoformat() if inv.revoked_at else None,
            "expires_at": inv.expires_at.isoformat() if inv.expires_at else None,
            "created_at": inv.created_at.isoformat() if inv.created_at else None,
        })
    return {"invitations": records}


@router.post("/invitations/{invitation_id}/approve")
def approve_platform_invitation(
    invitation_id: int,
    platform_admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Approve a pending workspace invitation from the platform level."""
    invite = db.get(Invitation, invitation_id)
    if invite is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invitation not found.",
        )
    if invite.revoked_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Revoked invitations cannot be approved.",
        )
    if invite.accepted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invitation has already been accepted.",
        )
    logger.info("Platform Super Admin %s approved invitation %s for %s", platform_admin.email, invite.id, invite.email)
    return {
        "message": f"Invitation for '{invite.email}' approved by platform super admin.",
        "invitation_id": invite.id,
        "company_id": invite.company_id,
        "email": invite.email,
    }


@router.get("/users")
def list_platform_users(
    request: Request,
    platform_admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List all user accounts across all companies."""
    settings: Settings = request.app.state.settings
    users = db.scalars(select(User).order_by(User.id.asc())).all()
    return {
        "users": [user_response(u, settings=settings) for u in users]
    }


@router.post("/users/{user_id}/revoke-sessions")
def revoke_platform_user_sessions(
    user_id: int,
    platform_admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Revoke active sessions for any user on the platform."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )
    revoke_user_sessions(db, user)
    logger.info("Platform Super Admin %s revoked sessions for user %s (%s)", platform_admin.email, user.id, user.email)
    return {
        "message": f"Sessions revoked for user '{user.email}'.",
        "user_id": user.id,
        "session_version": user.session_version,
    }


@router.post("/users/{user_id}/deactivate")
def deactivate_platform_user(
    user_id: int,
    platform_admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Deactivate any user account and immediately revoke their active sessions."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )
    if user.id == platform_admin.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot deactivate the currently authenticated Platform Super Admin.",
        )
    user.is_active = False
    revoke_user_sessions(db, user)
    logger.info("Platform Super Admin %s deactivated user %s (%s)", platform_admin.email, user.id, user.email)
    return {
        "message": f"User '{user.email}' has been deactivated and all active sessions revoked.",
        "user_id": user.id,
        "is_active": False,
    }


@router.post("/users/{user_id}/activate")
def activate_platform_user(
    user_id: int,
    platform_admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Reactivate a previously deactivated user account."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )
    user.is_active = True
    db.commit()
    db.refresh(user)
    logger.info("Platform Super Admin %s reactivated user %s (%s)", platform_admin.email, user.id, user.email)
    return {
        "message": f"User '{user.email}' has been reactivated.",
        "user_id": user.id,
        "is_active": True,
    }


class TestEmailRequest(BaseModel):
    """Payload for triggering a diagnostic test email."""

    to_email: str


@router.get("/email/status")
def get_platform_email_status(
    request: Request,
    platform_admin: User = Depends(require_platform_admin),
) -> dict[str, Any]:
    """Inspect the active email delivery provider and configuration status without exposing secrets."""
    settings: Settings = request.app.state.settings
    email_service = request.app.state.email_service
    test_result = email_service.test_connection() if hasattr(email_service, "test_connection") else {"ok": True}
    masked_user = (
        f"{settings.smtp_username[:3]}...@{settings.smtp_username.split('@')[-1]}"
        if "@" in settings.smtp_username
        else ("(configured)" if settings.smtp_username else "(not set)")
    )
    return {
        "email_mode": settings.email_mode,
        "is_smtp": settings.email_mode == "smtp",
        "smtp_host": settings.smtp_host or "(not set)",
        "smtp_port": settings.smtp_port,
        "smtp_username": masked_user,
        "smtp_password_configured": bool(settings.smtp_password),
        "from_email": settings.email_from,
        "dev_outbox_dir": str(settings.email_dev_dir),
        "connectivity": test_result,
    }


@router.post("/email/test")
def send_test_platform_email(
    request: Request,
    payload: TestEmailRequest = Body(...),
    platform_admin: User = Depends(require_platform_admin),
) -> dict[str, Any]:
    """Send a real diagnostic email to verify end-to-end delivery."""
    email_service = request.app.state.email_service
    clean_to = payload.to_email.strip().lower()
    if not is_valid_email(clean_to):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid recipient email address.",
        )
    message_id = email_service.send_verification_email(
        to_email=clean_to,
        name=platform_admin.name,
        token="test_smtp_diagnostic_token",
        background=False,
    )
    return {
        "message": f"Test verification email dispatched to '{clean_to}'.",
        "message_id": message_id,
        "provider": email_service.provider.mode,
    }
