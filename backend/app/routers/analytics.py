"""Company-scoped Analytics endpoints for MEMORA Phase 8B.

Provides summary metrics, query volume time-series, answer quality breakdown,
latency percentiles, unanswered topic analysis, cited knowledge sources,
and paginated query history.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.models import User
from app.db.session import get_db
from app.services.analytics_service import (
    get_analytics_summary,
    get_answer_quality_distribution,
    get_latency_metrics,
    get_query_history,
    get_query_volume_time_series,
    get_top_sources,
    get_unanswered_analysis,
)
from app.services.auth_service import get_current_user

router = APIRouter(prefix="/company/analytics", tags=["Company Analytics"])


@router.get("/summary")
def analytics_summary(
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    days: int | None = Query(default=None, ge=1, le=365),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retrieve company KPI analytics summary within the specified date range."""
    return get_analytics_summary(
        db=db,
        company_id=current_user.company_id,
        start_date=start_date,
        end_date=end_date,
        days=days,
    )


@router.get("/volume")
def query_volume(
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    days: int | None = Query(default=None, ge=1, le=365),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retrieve continuous daily query volume time series."""
    series = get_query_volume_time_series(
        db=db,
        company_id=current_user.company_id,
        start_date=start_date,
        end_date=end_date,
        days=days,
    )
    return {
        "company_id": current_user.company_id,
        "count": len(series),
        "series": series,
    }


@router.get("/quality")
def answer_quality(
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    days: int | None = Query(default=None, ge=1, le=365),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retrieve answer quality and answerability distributions."""
    return get_answer_quality_distribution(
        db=db,
        company_id=current_user.company_id,
        start_date=start_date,
        end_date=end_date,
        days=days,
    )


@router.get("/latency")
def latency_metrics(
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    days: int | None = Query(default=None, ge=1, le=365),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retrieve latency percentiles (average, median, p95) and pipeline breakdown."""
    return get_latency_metrics(
        db=db,
        company_id=current_user.company_id,
        start_date=start_date,
        end_date=end_date,
        days=days,
    )


@router.get("/unanswered")
def unanswered_analysis(
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    days: int | None = Query(default=None, ge=1, le=365),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Analyze queries that had insufficient evidence or were flagged as unanswerable."""
    return get_unanswered_analysis(
        db=db,
        company_id=current_user.company_id,
        start_date=start_date,
        end_date=end_date,
        days=days,
        limit=limit,
    )


@router.get("/sources")
def top_sources(
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    days: int | None = Query(default=None, ge=1, le=365),
    limit: int = Query(default=10, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retrieve the most frequently cited knowledge sources."""
    sources = get_top_sources(
        db=db,
        company_id=current_user.company_id,
        start_date=start_date,
        end_date=end_date,
        days=days,
        limit=limit,
    )
    return {
        "company_id": current_user.company_id,
        "count": len(sources),
        "sources": sources,
    }


@router.get("/history")
def query_history(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status: str | None = Query(default=None),
    search: str | None = Query(default=None, max_length=100),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    days: int | None = Query(default=None, ge=1, le=365),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retrieve paginated query history with search and status filters."""
    return get_query_history(
        db=db,
        company_id=current_user.company_id,
        page=page,
        page_size=page_size,
        status=status,
        search=search,
        start_date=start_date,
        end_date=end_date,
        days=days,
    )
