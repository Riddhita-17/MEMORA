"""Authentication and session management routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import User
from app.db.session import get_db
from app.services.account_service import (
    accept_invitation,
    issue_email_verification_and_send,
    request_password_reset,
    resend_verification_email,
    reset_password_with_token,
    verify_email_with_token,
)
from app.services.auth_service import (
    authenticate_user,
    ensure_csrf_token_for_request,
    get_current_user,
    issue_csrf_for_user,
    issue_session_for_user,
    register_company_and_admin,
    revoke_session_from_request,
    user_response,
)
from app.services.security import (
    clear_csrf_cookie,
    clear_session_cookie,
    set_csrf_cookie,
    set_session_cookie,
)

router = APIRouter(prefix="/auth", tags=["auth"])


class RegisterRequest(BaseModel):
    """Payload for registering a new company workspace and administrator."""

    name: Any = ""
    company_name: Any = ""
    email: Any = ""
    password: Any = ""
    company_id: Any = None


class LoginRequest(BaseModel):
    """Payload for email/password authentication."""

    email: Any = ""
    password: Any = ""


class VerifyEmailRequest(BaseModel):
    """Payload for confirming an account email verification token."""

    token: Any = ""


class EmailRequest(BaseModel):
    """Payload containing a target email address for verification resend or reset."""

    email: Any = ""


class ResetPasswordRequest(BaseModel):
    """Payload for applying a new password using a single-use reset token."""

    token: Any = ""
    password: Any = ""


class AcceptInvitationRequest(BaseModel):
    """Payload for accepting a workspace invitation token."""

    token: Any = ""
    name: Any = ""
    password: Any = ""
    role: Any = None
    company_id: Any = None


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(
    request: Request,
    payload: RegisterRequest = Body(default_factory=RegisterRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Register a company workspace and send email verification without creating a session."""
    if payload.company_id is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot register using a client-supplied company_id.",
        )

    settings: Settings = request.app.state.settings
    user = register_company_and_admin(
        db,
        name=payload.name,
        company_name=payload.company_name,
        email=payload.email,
        password=payload.password,
        settings=settings,
    )
    email_service = getattr(request.app.state, "email_service", None)
    if email_service is not None:
        issue_email_verification_and_send(
            db,
            user=user,
            email_service=email_service,
            settings=settings,
        )
    message = (
        "Company registered successfully. Please check your email to verify your account before logging in."
        if settings.require_email_verification
        else "Company registered successfully. Please log in."
    )
    return {
        "message": message,
        "user": user_response(user, settings=settings),
    }


@router.post("/login")
def login(
    request: Request,
    response: Response,
    payload: LoginRequest = Body(default_factory=LoginRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Authenticate user credentials and set signed session and CSRF cookies."""
    client_ip = (
        getattr(request.state, "client_ip", None)
        or (request.client.host if request.client and request.client.host else "unknown")
    )
    rate_limiter = getattr(request.app.state, "login_rate_limiter", None)
    settings: Settings = request.app.state.settings
    user = authenticate_user(
        db,
        email=payload.email,
        password=payload.password,
        client_ip=client_ip,
        rate_limiter=rate_limiter,
        require_email_verification=settings.require_email_verification,
    )
    token = issue_session_for_user(request, user)
    csrf_token = issue_csrf_for_user(request, user)
    set_session_cookie(response, token, settings)
    set_csrf_cookie(response, csrf_token, settings)
    return {
        "message": "Login successful.",
        "user": user_response(user, settings=settings),
        "csrf_token": csrf_token,
    }


@router.post("/verify-email")
def verify_email(
    request: Request,
    payload: VerifyEmailRequest = Body(default_factory=VerifyEmailRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Verify an account email using a single-use verification token."""
    user = verify_email_with_token(db, raw_token=payload.token)
    settings: Settings = request.app.state.settings
    return {
        "message": "Email verified successfully. You may now log in.",
        "user": user_response(user, settings=settings),
    }


@router.post("/resend-verification")
def resend_verification(
    request: Request,
    payload: EmailRequest = Body(default_factory=EmailRequest),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Send a fresh verification email with non-enumerating response and rate limiting."""
    client_ip = (
        getattr(request.state, "client_ip", None)
        or (request.client.host if request.client and request.client.host else "unknown")
    )
    settings: Settings = request.app.state.settings
    email_service = request.app.state.email_service
    action_limiter = getattr(request.app.state, "action_rate_limiter", None)
    message = resend_verification_email(
        db,
        email=payload.email,
        client_ip=client_ip,
        email_service=email_service,
        settings=settings,
        action_limiter=action_limiter,
    )
    return {"message": message}


@router.post("/forgot-password")
def forgot_password(
    request: Request,
    payload: EmailRequest = Body(default_factory=EmailRequest),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Request a password reset email with non-enumerating generic response."""
    client_ip = (
        getattr(request.state, "client_ip", None)
        or (request.client.host if request.client and request.client.host else "unknown")
    )
    settings: Settings = request.app.state.settings
    email_service = request.app.state.email_service
    action_limiter = getattr(request.app.state, "action_rate_limiter", None)
    message = request_password_reset(
        db,
        email=payload.email,
        client_ip=client_ip,
        email_service=email_service,
        settings=settings,
        action_limiter=action_limiter,
    )
    return {"message": message}


@router.post("/reset-password")
def reset_password(
    request: Request,
    payload: ResetPasswordRequest = Body(default_factory=ResetPasswordRequest),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Reset password using a single-use token and revoke all active sessions."""
    user = reset_password_with_token(
        db,
        raw_token=payload.token,
        password=payload.password,
    )
    login_limiter = getattr(request.app.state, "login_rate_limiter", None)
    if login_limiter is not None:
        client_ip = (
        getattr(request.state, "client_ip", None)
        or (request.client.host if request.client and request.client.host else "unknown")
    )
        login_limiter.clear_success(email=user.email, client_ip=client_ip)
    return {
        "message": "Password reset successfully. Please log in with your new password.",
    }


@router.post("/invitations/accept", status_code=status.HTTP_201_CREATED)
def accept_workspace_invitation(
    request: Request,
    payload: AcceptInvitationRequest = Body(default_factory=AcceptInvitationRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create an invited user strictly under the invitation's company and role."""
    if payload.company_id is not None or payload.role is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invitation role and company cannot be supplied by the client.",
        )
    settings: Settings = request.app.state.settings
    user = accept_invitation(
        db,
        raw_token=payload.token,
        name=payload.name,
        password=payload.password,
        settings=settings,
    )
    return {
        "message": "Invitation accepted successfully. Please log in.",
        "user": user_response(user, settings=settings),
    }


@router.get("/me")
def me(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Return the currently authenticated user's profile, company, and active CSRF token."""
    settings: Settings = request.app.state.settings
    csrf_token = ensure_csrf_token_for_request(request, response, current_user)
    return {
        "user": user_response(current_user, settings=settings),
        "csrf_token": csrf_token,
    }


@router.get("/csrf")
def csrf_token(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    """Ensure and return an active CSRF token for authenticated requests."""
    token = ensure_csrf_token_for_request(request, response, current_user)
    return {"csrf_token": token}


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Revoke server-side session version and clear session/CSRF cookies idempotently."""
    revoke_session_from_request(request, db)
    settings: Settings = request.app.state.settings
    clear_session_cookie(response, settings)
    clear_csrf_cookie(response, settings)
    return {"message": "Logged out successfully."}
