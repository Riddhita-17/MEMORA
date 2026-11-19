"""Authenticated hybrid retrieval diagnostics and search endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.db.models import User
from app.retrieval.registry import RetrievalRegistry, get_retrieval_registry
from app.services.auth_service import assert_company_scope, get_current_user

router = APIRouter(prefix="/retrieval", tags=["Hybrid Retrieval"])


class RetrievalSearchRequest(BaseModel):
    """Payload for unified FAISS + BM25 + Knowledge Graph hybrid retrieval."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, max_length=1000)
    vector_top_k: int = Field(default=15, ge=1, le=50)
    bm25_top_k: int = Field(default=15, ge=1, le=50)
    graph_top_k: int = Field(default=15, ge=1, le=50)
    top_k: int = Field(default=10, ge=1, le=30)
    use_reranker: bool = True
    include_review: bool = False
    company_id: int | str | None = None


@router.get("/health")
def retrieval_health(
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    registry: RetrievalRegistry = Depends(get_retrieval_registry),
) -> dict[str, object]:
    """Report non-secret availability and index/model diagnostics for hybrid retrieval."""
    assert_company_scope(
        current_user,
        header_company_id=x_company_id,
        query_company_id=company_id,
    )
    diag = registry.diagnostics()
    overall = (
        "ok"
        if (
            diag["faiss"]["available"]
            or diag["bm25"]["available"]
            or diag["graph"]["curated_counts"]["relationships_total"] > 0
        )
        else "degraded"
    )
    return {
        "status": overall,
        "workspace_company_id": current_user.company_id,
        **diag,
    }


@router.get("/diagnostics")
def retrieval_diagnostics(
    request: Request,
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    registry: RetrievalRegistry = Depends(get_retrieval_registry),
) -> dict[str, object]:
    """Return combined non-secret runtime settings summary and retrieval diagnostics."""
    assert_company_scope(
        current_user,
        header_company_id=x_company_id,
        query_company_id=company_id,
    )
    diag = registry.diagnostics()
    return {
        "workspace_company_id": current_user.company_id,
        "settings": request.app.state.settings.safe_summary(),
        "retrieval": diag,
    }


@router.post("/search")
def retrieval_search(
    payload: RetrievalSearchRequest,
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    registry: RetrievalRegistry = Depends(get_retrieval_registry),
) -> dict[str, object]:
    """Run unified FAISS + BM25 + Knowledge Graph hybrid retrieval with citations."""
    assert_company_scope(
        current_user,
        requested_company_id=payload.company_id,
        header_company_id=x_company_id,
        query_company_id=company_id,
    )
    try:
        result = registry.hybrid_retriever.search(
            payload.query,
            vector_top_k=payload.vector_top_k,
            bm25_top_k=payload.bm25_top_k,
            graph_top_k=payload.graph_top_k,
            top_k=payload.top_k,
            use_reranker=payload.use_reranker,
            include_review=payload.include_review,
            company_id=current_user.company_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    return {
        "workspace_company_id": current_user.company_id,
        **result,
    }
