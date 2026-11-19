"""Authenticated Knowledge Graph diagnostics, search, entity exploration, and analytics endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app.db.models import User
from app.retrieval.registry import RetrievalRegistry, get_retrieval_registry
from app.services.auth_service import assert_company_scope, get_current_user

router = APIRouter(prefix="/graph", tags=["Knowledge Graph"])


class GraphSearchRequest(BaseModel):
    """Payload for querying entities and relationships from the Knowledge Graph."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, max_length=1000)
    entity_type: str | None = Field(default=None, max_length=64)
    relationship_type: str | None = Field(default=None, max_length=64)
    include_review: bool = False
    limit: int = Field(default=15, ge=1, le=100)
    company_id: int | str | None = None


@router.get("/health")
def graph_health(
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    registry: RetrievalRegistry = Depends(get_retrieval_registry),
) -> dict[str, object]:
    """Return active Knowledge Graph backend, Neo4j fallback status, and entity/edge counts."""
    assert_company_scope(
        current_user,
        header_company_id=x_company_id,
        query_company_id=company_id,
    )
    summary = registry.kg_store.health_summary(company_id=current_user.company_id)
    counts = summary["curated_counts"]
    overall = (
        "ok"
        if counts["entities_total"] > 0 and counts["relationships_total"] > 0
        else "degraded"
    )
    return {
        "status": overall,
        "workspace_company_id": current_user.company_id,
        **summary,
    }


@router.get("/overview")
def graph_overview(
    include_review: bool = Query(default=False),
    include_expanded: bool = Query(default=False),
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    registry: RetrievalRegistry = Depends(get_retrieval_registry),
) -> dict[str, object]:
    """Retrieve company-scoped graph statistics, category & relationship distributions, and hubs."""
    assert_company_scope(
        current_user,
        header_company_id=x_company_id,
        query_company_id=company_id,
    )
    return registry.kg_store.get_graph_overview(
        company_id=current_user.company_id,
        include_review=include_review,
        include_expanded=include_expanded,
    )


@router.get("/entities")
def list_graph_entities(
    q: str | None = Query(default=None, max_length=300),
    entity_type: str | None = Query(default=None, max_length=64),
    provenance: str | None = Query(default=None, max_length=32),
    page: int = Query(default=1, ge=1),
    page_size: int | None = Query(default=None, ge=1, le=200),
    include_review: bool = Query(default=False),
    include_expanded: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    registry: RetrievalRegistry = Depends(get_retrieval_registry),
) -> dict[str, object]:
    """List or search curated Knowledge Graph entities preserving entity IDs and provenance."""
    assert_company_scope(
        current_user,
        header_company_id=x_company_id,
        query_company_id=company_id,
    )
    effective_limit = limit if page_size is None else page_size
    entities, backend = registry.kg_store.list_entities(
        query=q,
        entity_type=entity_type,
        include_review=include_review,
        include_expanded=include_expanded,
        provenance=provenance,
        page=page,
        page_size=page_size,
        limit=effective_limit,
        company_id=current_user.company_id,
    )
    return {
        "workspace_company_id": current_user.company_id,
        "backend": backend,
        "include_review": include_review,
        "include_expanded": include_expanded,
        "count": len(entities),
        "entities": entities,
    }


@router.get("/entities/{entity_id}")
def get_graph_entity_detail(
    entity_id: str,
    include_review: bool = Query(default=False),
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    registry: RetrievalRegistry = Depends(get_retrieval_registry),
) -> dict[str, object]:
    """Retrieve complete entity details, incoming/outgoing relationships, and connected entities."""
    assert_company_scope(
        current_user,
        header_company_id=x_company_id,
        query_company_id=company_id,
    )
    detail = registry.kg_store.get_entity_detail(
        entity_id=entity_id,
        company_id=current_user.company_id,
        include_review=include_review,
    )
    if detail is None:
        raise HTTPException(
            status_code=404,
            detail=f"Entity '{entity_id}' not found or not accessible within this workspace.",
        )
    return detail


@router.get("/entities/{entity_id}/neighbors")
def get_graph_entity_neighbors(
    entity_id: str,
    depth: int = Query(default=1, ge=1, le=3),
    relationship_type: str | None = Query(default=None, max_length=64),
    entity_type: str | None = Query(default=None, max_length=64),
    include_review: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    registry: RetrievalRegistry = Depends(get_retrieval_registry),
) -> dict[str, object]:
    """Explore neighbor subgraph around an entity up to bounded depth (max 3)."""
    assert_company_scope(
        current_user,
        header_company_id=x_company_id,
        query_company_id=company_id,
    )
    subgraph = registry.kg_store.get_neighbors(
        entity_id=entity_id,
        depth=depth,
        relationship_type=relationship_type,
        entity_type=entity_type,
        include_review=include_review,
        limit=limit,
        company_id=current_user.company_id,
    )
    if subgraph is None:
        raise HTTPException(
            status_code=404,
            detail=f"Entity '{entity_id}' not found or not accessible within this workspace.",
        )
    return subgraph


@router.get("/relationships")
def list_graph_relationships(
    q: str | None = Query(default=None, max_length=300),
    relationship_type: str | None = Query(default=None, max_length=64),
    source_id: str | None = Query(default=None, max_length=100),
    target_id: str | None = Query(default=None, max_length=100),
    provenance: str | None = Query(default=None, max_length=32),
    page: int = Query(default=1, ge=1),
    page_size: int | None = Query(default=None, ge=1, le=200),
    include_review: bool = Query(default=False),
    include_expanded: bool = Query(default=False),
    top_k: int = Query(default=50, ge=1, le=200),
    limit: int | None = Query(default=None, ge=1, le=200),
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    registry: RetrievalRegistry = Depends(get_retrieval_registry),
) -> dict[str, object]:
    """List or search Knowledge Graph relationships preserving edge IDs and evidence citations."""
    assert_company_scope(
        current_user,
        header_company_id=x_company_id,
        query_company_id=company_id,
    )
    effective_limit = limit if limit is not None else top_k
    relationships, backend = registry.kg_store.search_relationships(
        query=q,
        relationship_type=relationship_type,
        source_id=source_id,
        target_id=target_id,
        include_review=include_review,
        include_expanded=include_expanded,
        provenance=provenance,
        page=page,
        page_size=page_size,
        top_k=effective_limit,
        company_id=current_user.company_id,
    )
    return {
        "workspace_company_id": current_user.company_id,
        "backend": backend,
        "include_review": include_review,
        "include_expanded": include_expanded,
        "count": len(relationships),
        "relationships": relationships,
    }


@router.get("/expansion/summary")
def graph_expansion_summary(
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    registry: RetrievalRegistry = Depends(get_retrieval_registry),
) -> dict[str, object]:
    """Retrieve Phase 6 Controlled Knowledge Graph Expansion metrics and telemetry."""
    assert_company_scope(
        current_user,
        header_company_id=x_company_id,
        query_company_id=company_id,
    )
    summary = registry.kg_store.get_expansion_summary()
    return {
        "workspace_company_id": current_user.company_id,
        **summary,
    }


@router.get("/search")
def search_graph_get(
    q: str = Query(..., min_length=1, max_length=300),
    entity_type: str | None = Query(default=None, max_length=64),
    relationship_type: str | None = Query(default=None, max_length=64),
    include_review: bool = Query(default=False),
    provenance: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=15, ge=1, le=100),
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    registry: RetrievalRegistry = Depends(get_retrieval_registry),
) -> dict[str, object]:
    """Search both entities and relationships for a query string via GET."""
    assert_company_scope(
        current_user,
        header_company_id=x_company_id,
        query_company_id=company_id,
    )
    cleaned_query = q.strip()
    if not cleaned_query:
        raise HTTPException(
            status_code=422,
            detail="Query cannot be empty.",
        )

    entities, entities_backend = registry.kg_store.list_entities(
        query=cleaned_query,
        entity_type=entity_type,
        include_review=include_review,
        provenance=provenance,
        limit=limit,
        company_id=current_user.company_id,
    )
    relationships, rel_backend = registry.kg_store.search_relationships(
        query=cleaned_query,
        relationship_type=relationship_type,
        include_review=include_review,
        provenance=provenance,
        top_k=limit,
        company_id=current_user.company_id,
    )
    return {
        "workspace_company_id": current_user.company_id,
        "query": cleaned_query,
        "backend": rel_backend or entities_backend,
        "include_review": include_review,
        "entity_count": len(entities),
        "relationship_count": len(relationships),
        "entities": entities,
        "relationships": relationships,
    }


@router.post("/search")
def search_graph(
    payload: GraphSearchRequest,
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    registry: RetrievalRegistry = Depends(get_retrieval_registry),
) -> dict[str, object]:
    """Search both entities and relationships for a natural-language query via POST."""
    assert_company_scope(
        current_user,
        requested_company_id=payload.company_id,
        header_company_id=x_company_id,
        query_company_id=company_id,
    )
    cleaned_query = payload.query.strip()
    if not cleaned_query:
        raise HTTPException(
            status_code=422,
            detail="Query cannot be empty.",
        )

    entities, entities_backend = registry.kg_store.list_entities(
        query=cleaned_query,
        entity_type=payload.entity_type,
        include_review=payload.include_review,
        limit=payload.limit,
        company_id=current_user.company_id,
    )
    relationships, rel_backend = registry.kg_store.search_relationships(
        query=cleaned_query,
        relationship_type=payload.relationship_type,
        include_review=payload.include_review,
        top_k=payload.limit,
        company_id=current_user.company_id,
    )
    return {
        "workspace_company_id": current_user.company_id,
        "query": cleaned_query,
        "backend": rel_backend or entities_backend,
        "include_review": payload.include_review,
        "entity_count": len(entities),
        "relationship_count": len(relationships),
        "entities": entities,
        "relationships": relationships,
    }
