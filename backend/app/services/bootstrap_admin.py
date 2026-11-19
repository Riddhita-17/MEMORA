"""Designated Platform Super Admin bootstrap and platform workspace reservation logic."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import (
    Company,
    Document,
    ROLE_SUPERADMIN,
    SCOPE_PLATFORM,
    User,
)

logger = logging.getLogger(__name__)

PLATFORM_COMPANY_NAME = "MEMORA Platform"


def get_or_create_platform_company(db: Session) -> Company:
    """Return the dedicated platform administration workspace, creating it if needed."""
    platform_company = db.scalar(
        select(Company).where(func.lower(Company.name) == PLATFORM_COMPANY_NAME.lower())
    )
    if platform_company is not None:
        return platform_company

    platform_company = Company(name=PLATFORM_COMPANY_NAME)
    db.add(platform_company)
    db.commit()
    db.refresh(platform_company)
    logger.info("Created dedicated platform administration workspace company_id=%s", platform_company.id)
    return platform_company


def resolve_main_company(db: Session, settings: Settings | None = None) -> Company:
    """Resolve the active primary tenant company workspace safely and idempotently."""
    # Find all companies whose name matches 'memora' (case-insensitive) excluding platform company
    memora_companies = db.scalars(
        select(Company)
        .where(
            func.lower(Company.name) == "memora",
            Company.name != PLATFORM_COMPANY_NAME,
        )
        .order_by(Company.id.asc())
    ).all()

    if memora_companies:
        # Score each company by the number of active documents
        best_company = None
        max_docs = -1
        for comp in memora_companies:
            doc_count = db.scalar(
                select(func.count(Document.id)).where(
                    Document.company_id == comp.id,
                    Document.status != "deleted",
                )
            ) or 0
            if doc_count > max_docs:
                max_docs = doc_count
                best_company = comp

        if best_company is not None and max_docs > 0:
            return best_company

        return memora_companies[0]

    # If no company named 'Memora' exists, find the earliest tenant company
    first_company = db.scalar(
        select(Company)
        .where(Company.name != PLATFORM_COMPANY_NAME)
        .order_by(Company.id.asc())
    )
    if first_company is not None:
        return first_company

    # Fresh DB: create the initial Memora company workspace
    new_company = Company(name="Memora")
    db.add(new_company)
    db.commit()
    db.refresh(new_company)
    logger.info("Created initial MEMORA tenant workspace company_id=%s", new_company.id)
    return new_company


def resolve_main_company_id(db: Session, settings: Settings | None = None) -> int:
    """Return the primary MEMORA tenant company ID."""
    return resolve_main_company(db, settings=settings).id


def bootstrap_platform_admin(
    db: Session,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Audit and idempotently configure the Platform Super Admin account.

    Requirements:
    - tingareriddhita18@gmail.com must be the designated platform owner account.
    - It must have its own authentication identity, email verification, and session.
    - It must NOT be attached to Company 4 (or any ordinary company workspace user).
    - It receives platform-level super admin scope (is_platform_admin=True, account_scope='platform').
    - If the account exists, update its scope safely without resetting credentials or sessions.
    - If it does not exist, do NOT invent credentials; reserve the platform slot.
    """
    resolved_settings = settings or get_settings()
    platform_email = (
        getattr(resolved_settings, "platform_admin_email", None)
        or getattr(resolved_settings, "main_admin_email", "tingareriddhita18@gmail.com")
    ).strip().lower()

    if not platform_email:
        return {
            "status": "unconfigured",
            "message": "No platform admin email configured in settings.",
        }

    platform_company = get_or_create_platform_company(db)

    existing_user = db.scalar(
        select(User).where(func.lower(User.email) == platform_email)
    )

    if existing_user is not None:
        changed = False
        # Move user OUT of Company 4 into the dedicated platform workspace
        if existing_user.company_id != platform_company.id:
            logger.info(
                "Detaching platform owner %s from tenant company %s to platform workspace %s",
                platform_email,
                existing_user.company_id,
                platform_company.id,
            )
            existing_user.company_id = platform_company.id
            changed = True

        if getattr(existing_user, "account_scope", "company") != SCOPE_PLATFORM:
            existing_user.account_scope = SCOPE_PLATFORM
            changed = True

        if not getattr(existing_user, "is_platform_admin", False):
            existing_user.is_platform_admin = True
            changed = True

        if getattr(existing_user, "platform_role", None) != ROLE_SUPERADMIN:
            existing_user.platform_role = ROLE_SUPERADMIN
            changed = True

        if (existing_user.role or "").strip().lower() != ROLE_SUPERADMIN:
            existing_user.role = ROLE_SUPERADMIN
            changed = True

        if changed:
            try:
                db.commit()
                db.refresh(existing_user)
                logger.info(
                    "Configured %s as Platform Super Admin in workspace id=%s (scope=platform)",
                    platform_email,
                    platform_company.id,
                )
            except Exception as exc:
                db.rollback()
                logger.exception("Failed to update Platform Super Admin account: %s", exc)
                raise

        return {
            "status": "active",
            "message": f"Designated Platform Super Admin ({platform_email}) is active.",
            "user_id": existing_user.id,
            "email": existing_user.email,
            "role": existing_user.role,
            "account_scope": existing_user.account_scope,
            "is_platform_admin": bool(existing_user.is_platform_admin),
            "platform_role": existing_user.platform_role,
            "platform_company_id": platform_company.id,
            "email_verified": bool(existing_user.email_verified),
        }

    # Account does not exist yet. Do NOT silently create credentials.
    logger.info(
        "Designated Platform Super Admin (%s) not found in database. Reserved platform slot in workspace id=%s.",
        platform_email,
        platform_company.id,
    )
    return {
        "status": "pending_registration",
        "message": (
            f"Platform Super Admin slot for '{platform_email}' is reserved in platform workspace "
            f"(ID: {platform_company.id}). Awaiting user registration or invitation acceptance."
        ),
        "email": platform_email,
        "account_scope": SCOPE_PLATFORM,
        "is_platform_admin": True,
        "platform_role": ROLE_SUPERADMIN,
        "role": ROLE_SUPERADMIN,
        "platform_company_id": platform_company.id,
    }


# Backwards compatibility alias
bootstrap_main_admin = bootstrap_platform_admin


if __name__ == "__main__":
    import json
    import sys
    from app.config import load_settings
    from app.db.session import create_db_engine, init_db
    from sqlalchemy.orm import sessionmaker

    cfg = load_settings()
    engine = create_db_engine(cfg.database_path)
    init_db(engine)
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as session:
        result = bootstrap_platform_admin(session, cfg)
        print("MEMORA Platform Super Admin Bootstrap:")
        print(json.dumps(result, indent=2))
    sys.exit(0)
