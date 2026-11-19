"""Company settings and tenant-scoped workspace routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Header, Query, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.models import User
from app.db.session import get_db
from app.services.account_service import (
    activate_company_user,
    create_company_invitation,
    deactivate_company_user,
    invitation_response,
    list_company_invitations,
    list_company_users,
    revoke_company_invitation,
    revoke_company_user_sessions,
)
from app.services.auth_service import (
    assert_company_scope,
    company_response,
    get_current_user,
    is_valid_email,
    update_company_settings,
    user_response,
)

router = APIRouter(tags=["company"])


class CompanySettingsUpdateRequest(BaseModel):
    """Payload for updating the authenticated user's company profile."""

    company_name: Any = None
    admin_name: Any = None
    company_id: Any = None


class CreateInvitationRequest(BaseModel):
    """Payload for admin-initiated workspace teammate invitations."""

    email: Any = ""
    role: Any = "member"
    company_id: Any = None


@router.get("/company/invitations")
def get_company_invitations(
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List invitations strictly for the authenticated admin's company."""
    assert_company_scope(
        current_user,
        query_company_id=company_id,
        header_company_id=x_company_id,
    )
    return {
        "invitations": list_company_invitations(db, admin_user=current_user),
    }


@router.post("/company/invitations", status_code=status.HTTP_201_CREATED)
def post_company_invitation(
    request: Request,
    payload: CreateInvitationRequest = Body(default_factory=CreateInvitationRequest),
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a single-use teammate invitation scoped to the admin's company."""
    assert_company_scope(
        current_user,
        requested_company_id=payload.company_id,
        query_company_id=company_id,
        header_company_id=x_company_id,
    )
    invite = create_company_invitation(
        db,
        inviter=current_user,
        email=payload.email,
        role=payload.role,
        email_service=request.app.state.email_service,
        settings=request.app.state.settings,
        is_valid_email_fn=is_valid_email,
    )
    email_service = request.app.state.email_service
    delivery_mode = getattr(getattr(email_service, "provider", None), "mode", "dev_outbox")
    if delivery_mode == "smtp":
        message = "Invitation sent successfully via SMTP server."
    else:
        message = "Invitation created and logged to development outbox (instance/dev_emails)."
    return {
        "message": message,
        "invitation": invitation_response(invite),
        "delivery_mode": delivery_mode,
    }


@router.get("/company/users")
def get_company_users(
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List employees strictly for the authenticated admin's company."""
    assert_company_scope(
        current_user,
        query_company_id=company_id,
        header_company_id=x_company_id,
    )
    return {
        "users": list_company_users(db, admin_user=current_user),
    }


@router.post("/company/users/{user_id}/deactivate")
def post_deactivate_company_user(
    request: Request,
    user_id: int,
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Deactivate an employee and immediately invalidate all their active sessions."""
    assert_company_scope(
        current_user,
        query_company_id=company_id,
        header_company_id=x_company_id,
    )
    user = deactivate_company_user(db, admin_user=current_user, user_id=user_id)
    settings = request.app.state.settings
    return {
        "message": f"Employee '{user.email}' deactivated and sessions revoked.",
        "user_id": user.id,
        "is_active": False,
        "user": user_response(user, settings=settings),
    }


@router.post("/company/users/{user_id}/activate")
def post_activate_company_user(
    request: Request,
    user_id: int,
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Reactivate a previously deactivated employee."""
    assert_company_scope(
        current_user,
        query_company_id=company_id,
        header_company_id=x_company_id,
    )
    user = activate_company_user(db, admin_user=current_user, user_id=user_id)
    settings = request.app.state.settings
    return {
        "message": f"Employee '{user.email}' reactivated successfully.",
        "user_id": user.id,
        "is_active": True,
        "user": user_response(user, settings=settings),
    }


@router.post("/company/users/{user_id}/revoke-sessions")
def post_revoke_company_user_sessions(
    request: Request,
    user_id: int,
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Revoke all active sessions for an employee in the company."""
    assert_company_scope(
        current_user,
        query_company_id=company_id,
        header_company_id=x_company_id,
    )
    user = revoke_company_user_sessions(db, admin_user=current_user, user_id=user_id)
    settings = request.app.state.settings
    return {
        "message": f"All sessions revoked for employee '{user.email}'.",
        "user": user_response(user, settings=settings),
    }


@router.delete("/company/invitations/{invitation_id}")
def delete_company_invitation(
    request: Request,
    invitation_id: int,
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Revoke a pending invitation strictly within the admin's company."""
    assert_company_scope(
        current_user,
        query_company_id=company_id,
        header_company_id=x_company_id,
    )
    invite = revoke_company_invitation(
        db,
        admin_user=current_user,
        invitation_id=invitation_id,
        settings=request.app.state.settings,
    )
    return {
        "message": "Invitation revoked.",
        "invitation": invitation_response(invite),
    }


@router.get("/company/settings")
def get_company_settings(
    request: Request,
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Return settings strictly for the authenticated user's company."""
    assert_company_scope(
        current_user,
        query_company_id=company_id,
        header_company_id=x_company_id,
    )
    settings = request.app.state.settings
    return {
        "company": company_response(current_user.company),
        "user": user_response(current_user, settings=settings),
    }


@router.patch("/company/settings")
def patch_company_settings(
    request: Request,
    payload: CompanySettingsUpdateRequest = Body(
        default_factory=CompanySettingsUpdateRequest
    ),
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update company display name and administrator name for the active workspace."""
    assert_company_scope(
        current_user,
        requested_company_id=payload.company_id,
        query_company_id=company_id,
        header_company_id=x_company_id,
    )
    updated_user = update_company_settings(
        db,
        user=current_user,
        company_name=payload.company_name,
        admin_name=payload.admin_name,
    )
    settings = request.app.state.settings
    return {
        "message": "Company settings updated successfully.",
        "company": company_response(updated_user.company),
        "user": user_response(updated_user, settings=settings),
    }


@router.get("/companies/{company_id}")
def get_company_by_id(
    request: Request,
    company_id: int,
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Return company details only when the path matches the authenticated company."""
    assert_company_scope(
        current_user,
        requested_company_id=company_id,
        header_company_id=x_company_id,
    )
    settings = request.app.state.settings
    return {
        "company": company_response(current_user.company),
        "user": user_response(current_user, settings=settings),
    }
