"""Authenticated FastAPI routes for Experts, Decisions, and Risks."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Query

from app.db.models import User
from app.services.auth_service import assert_company_scope, get_current_user
from app.services.decisions_service import filter_decisions_catalog
from app.services.domain_catalog import DomainCatalog, get_domain_catalog
from app.services.experts_service import filter_experts_catalog
from app.services.risks_service import filter_risks_catalog

router = APIRouter(tags=["domain"])


@router.get("/experts")
def list_experts(
    q: str | None = Query(default=None, description="Optional free-text search filter"),
    role: str | None = Query(default=None, description="Optional role filter"),
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    catalog: DomainCatalog = Depends(get_domain_catalog),
) -> dict[str, Any]:
    """Return extracted people and ACCEPT-verified KG owners with provenance."""
    assert_company_scope(
        current_user,
        query_company_id=company_id,
        header_company_id=x_company_id,
    )
    filtered = filter_experts_catalog(catalog.experts, query=q, role=role)
    return {
        "workspace_company_id": current_user.company_id,
        "total": len(filtered),
        "experts": filtered,
        "kg_review_excluded": catalog.kg_review_excluded,
    }


@router.get("/decisions")
def list_decisions(
    q: str | None = Query(default=None, description="Optional free-text search filter"),
    category: str | None = Query(default=None, description="Optional decision category filter"),
    status_filter: str | None = Query(
        default=None,
        alias="status",
        description="Optional decision status filter",
    ),
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    catalog: DomainCatalog = Depends(get_domain_catalog),
) -> dict[str, Any]:
    """Return documented ADR and decision-log records with source provenance."""
    assert_company_scope(
        current_user,
        query_company_id=company_id,
        header_company_id=x_company_id,
    )
    filtered = filter_decisions_catalog(
        catalog.decisions,
        query=q,
        category=category,
        status_filter=status_filter,
    )
    return {
        "workspace_company_id": current_user.company_id,
        "total": len(filtered),
        "decisions": filtered,
        "kg_review_excluded": catalog.kg_review_excluded,
    }


@router.get("/risks")
def list_risks(
    q: str | None = Query(default=None, description="Optional free-text search filter"),
    category: str | None = Query(default=None, description="Optional risk category filter"),
    priority_level: str | None = Query(
        default=None,
        description="Optional triage priority level (Critical, High, Medium, Low)",
    ),
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    catalog: DomainCatalog = Depends(get_domain_catalog),
) -> dict[str, Any]:
    """Return heuristic-triaged documented risk records with source provenance."""
    assert_company_scope(
        current_user,
        query_company_id=company_id,
        header_company_id=x_company_id,
    )
    filtered = filter_risks_catalog(
        catalog.risks,
        query=q,
        category=category,
        priority_level=priority_level,
    )
    return {
        "workspace_company_id": current_user.company_id,
        "total": len(filtered),
        "risks": filtered,
        "kg_review_excluded": catalog.kg_review_excluded,
    }
