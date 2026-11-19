"""Startup-cached domain catalog holding extracted Experts, Decisions, and Risks."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Request, status

from app.config import Settings
from app.services.corpus_utils import load_deduplicated_cleaned_documents
from app.services.decisions_service import build_decisions_catalog
from app.services.experts_service import build_experts_catalog
from app.services.risks_service import build_risks_catalog

if TYPE_CHECKING:
    from app.retrieval.registry import RetrievalRegistry

logger = logging.getLogger(__name__)


@dataclass
class DomainCatalog:
    """In-memory startup-cached catalog for Experts, Decisions, and Risks."""

    experts: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    risks: list[dict[str, Any]] = field(default_factory=list)
    raw_documents_count: int = 0
    deduplicated_documents_count: int = 0
    kg_review_excluded: bool = True
    available: bool = False
    init_error: str | None = None

    def summary(self) -> dict[str, Any]:
        """Return non-sensitive startup diagnostics for /health."""
        return {
            "available": self.available,
            "raw_documents_count": self.raw_documents_count,
            "deduplicated_documents_count": self.deduplicated_documents_count,
            "experts_count": len(self.experts),
            "decisions_count": len(self.decisions),
            "risks_count": len(self.risks),
            "kg_review_excluded": self.kg_review_excluded,
            "init_error": self.init_error,
        }


def build_domain_catalog(
    settings: Settings,
    retrieval: RetrievalRegistry | None,
) -> DomainCatalog:
    """Extract and cache Experts, Decisions, and Risks once using deduplicated docs and ACCEPT KG."""
    kg_store = retrieval.kg_store if retrieval is not None else None
    chunks_df = retrieval.chunks_df if retrieval is not None else None

    try:
        dedup_df, raw_count = load_deduplicated_cleaned_documents(settings.cleaned_docs_path)
    except Exception as exc:
        logger.warning("Domain catalog disabled cleanly because dataset failed to load: %s", exc)
        return DomainCatalog(available=False, init_error=str(exc))

    try:
        experts = build_experts_catalog(dedup_df, kg_store=kg_store)
        decisions = build_decisions_catalog(dedup_df, chunks_df=chunks_df, kg_store=kg_store)
        risks = build_risks_catalog(dedup_df, chunks_df=chunks_df, kg_store=kg_store)
    except Exception as exc:
        logger.exception("Domain catalog extraction failed")
        return DomainCatalog(
            raw_documents_count=raw_count,
            deduplicated_documents_count=len(dedup_df),
            available=False,
            init_error=str(exc),
        )

    logger.info(
        "Domain catalog ready docs=%d (dedup from %d) experts=%d decisions=%d risks=%d",
        len(dedup_df),
        raw_count,
        len(experts),
        len(decisions),
        len(risks),
    )
    return DomainCatalog(
        experts=experts,
        decisions=decisions,
        risks=risks,
        raw_documents_count=raw_count,
        deduplicated_documents_count=len(dedup_df),
        kg_review_excluded=True,
        available=True,
        init_error=None,
    )


def ensure_app_domain_catalog(application: FastAPI) -> DomainCatalog:
    """Attach a cached DomainCatalog onto app.state during FastAPI lifespan."""
    existing = getattr(application.state, "domain_catalog", None)
    if isinstance(existing, DomainCatalog):
        return existing

    settings: Settings = application.state.settings
    retrieval: RetrievalRegistry | None = getattr(application.state, "retrieval", None)
    catalog = build_domain_catalog(settings, retrieval)
    application.state.domain_catalog = catalog
    return catalog


def dispose_app_domain_catalog(application: FastAPI) -> None:
    """Release cached domain catalog references on application shutdown."""
    application.state.domain_catalog = None


def get_domain_catalog(request: Request) -> DomainCatalog:
    """FastAPI dependency returning initialized startup DomainCatalog or raising 503 cleanly."""
    catalog = getattr(request.app.state, "domain_catalog", None)
    if not isinstance(catalog, DomainCatalog):
        catalog = ensure_app_domain_catalog(request.app)

    if not catalog.available:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=catalog.init_error or "Domain intelligence catalog is currently unavailable.",
        )
    return catalog
