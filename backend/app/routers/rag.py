"""Authenticated KG-grounded RAG Question Answering endpoints (/ask, /query, and /ask/stream)."""

from __future__ import annotations

import json
from typing import Iterator

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.db.models import User
from app.rag.llm_provider import GroqLLMProvider, get_llm_provider
from app.retrieval.registry import RetrievalRegistry, get_retrieval_registry
from app.services.analytics_service import record_query_log
from app.services.auth_service import assert_company_scope, get_current_user
from app.services.memora_service import answer_query, stream_answer_query

router = APIRouter(tags=["RAG Question Answering"])


class RagQueryRequest(BaseModel):
    """Unified request body supporting both Purvaja ('query') and Riddhita ('question') keys."""

    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(default=None, max_length=1000)
    question: str | None = Field(default=None, max_length=1000)
    vector_top_k: int = Field(default=15, ge=1, le=50)
    bm25_top_k: int = Field(default=15, ge=1, le=50)
    graph_top_k: int = Field(default=15, ge=1, le=50)
    top_k: int = Field(default=5, ge=1, le=20)
    use_reranker: bool = True
    include_review: bool = False
    company_id: int | str | None = None


def _run_rag_endpoint(
    *,
    payload: RagQueryRequest,
    company_id: str | None,
    x_company_id: str | None,
    current_user: User,
    registry: RetrievalRegistry,
    llm_provider: GroqLLMProvider,
    request: Request | None = None,
) -> dict[str, object]:
    """Shared handler enforcing auth, company scope, input validation, and RAG execution."""
    assert_company_scope(
        current_user,
        requested_company_id=payload.company_id,
        header_company_id=x_company_id,
        query_company_id=company_id,
    )

    raw_question = payload.query if payload.query is not None else payload.question
    cleaned_question = (raw_question or "").strip()
    if not cleaned_question:
        raise HTTPException(
            status_code=422,
            detail="A non-empty 'query' or 'question' field is required.",
        )

    result = answer_query(
        cleaned_question,
        hybrid_retriever=registry.hybrid_retriever,
        llm_provider=llm_provider,
        vector_top_k=payload.vector_top_k,
        bm25_top_k=payload.bm25_top_k,
        graph_top_k=payload.graph_top_k,
        top_k=payload.top_k,
        use_reranker=payload.use_reranker,
        include_review=payload.include_review,
        company_id=current_user.company_id,
    )

    if request is not None and getattr(request.app.state, "session_factory", None) is not None:
        try:
            record_query_log(
                session_factory=request.app.state.session_factory,
                company_id=current_user.company_id,
                user_id=current_user.id,
                query_text=cleaned_question,
                result_data=result,
            )
        except Exception:
            pass

    return {
        "workspace_company_id": current_user.company_id,
        **result,
    }


def _run_rag_stream_endpoint(
    *,
    payload: RagQueryRequest,
    company_id: str | None,
    x_company_id: str | None,
    current_user: User,
    registry: RetrievalRegistry,
    llm_provider: GroqLLMProvider,
    request: Request | None = None,
) -> StreamingResponse:
    """Shared SSE stream handler with auth, company scope, and incremental delivery."""
    assert_company_scope(
        current_user,
        requested_company_id=payload.company_id,
        header_company_id=x_company_id,
        query_company_id=company_id,
    )

    raw_question = payload.query if payload.query is not None else payload.question
    cleaned_question = (raw_question or "").strip()
    if not cleaned_question:
        raise HTTPException(
            status_code=422,
            detail="A non-empty 'query' or 'question' field is required.",
        )

    event_iter = stream_answer_query(
        cleaned_question,
        hybrid_retriever=registry.hybrid_retriever,
        llm_provider=llm_provider,
        vector_top_k=payload.vector_top_k,
        bm25_top_k=payload.bm25_top_k,
        graph_top_k=payload.graph_top_k,
        top_k=payload.top_k,
        use_reranker=payload.use_reranker,
        include_review=payload.include_review,
        company_id=current_user.company_id,
    )

    session_factory = getattr(request.app.state, "session_factory", None) if request is not None else None

    def _sse_generator() -> Iterator[str]:
        final_data: dict[str, Any] | None = None
        for event in event_iter:
            event_name = event.get("event", "message")
            event_data = event.get("data", {})
            if event_name == "done" and isinstance(event_data, dict):
                event_data["workspace_company_id"] = current_user.company_id
                final_data = event_data
            yield f"event: {event_name}\ndata: {json.dumps(event_data)}\n\n"

        if final_data is not None and session_factory is not None:
            try:
                record_query_log(
                    session_factory=session_factory,
                    company_id=current_user.company_id,
                    user_id=current_user.id,
                    query_text=cleaned_question,
                    result_data=final_data,
                )
            except Exception:
                pass

    return StreamingResponse(
        _sse_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/ask")
def ask_memora(
    payload: RagQueryRequest,
    request: Request,
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    registry: RetrievalRegistry = Depends(get_retrieval_registry),
    llm_provider: GroqLLMProvider = Depends(get_llm_provider),
) -> dict[str, object]:
    """Answer an organizational question using hybrid + KG retrieval and Groq verification."""
    return _run_rag_endpoint(
        payload=payload,
        company_id=company_id,
        x_company_id=x_company_id,
        current_user=current_user,
        registry=registry,
        llm_provider=llm_provider,
        request=request,
    )


@router.post("/ask/stream")
def ask_memora_stream(
    payload: RagQueryRequest,
    request: Request,
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    registry: RetrievalRegistry = Depends(get_retrieval_registry),
    llm_provider: GroqLLMProvider = Depends(get_llm_provider),
) -> StreamingResponse:
    """Stream an organizational question answer via Server-Sent Events (SSE)."""
    return _run_rag_stream_endpoint(
        payload=payload,
        company_id=company_id,
        x_company_id=x_company_id,
        current_user=current_user,
        registry=registry,
        llm_provider=llm_provider,
        request=request,
    )


@router.post("/query")
def query_memora(
    payload: RagQueryRequest,
    request: Request,
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    registry: RetrievalRegistry = Depends(get_retrieval_registry),
    llm_provider: GroqLLMProvider = Depends(get_llm_provider),
) -> dict[str, object]:
    """Riddhita-compatible RAG endpoint sharing the unified verified pipeline with /ask."""
    return _run_rag_endpoint(
        payload=payload,
        company_id=company_id,
        x_company_id=x_company_id,
        current_user=current_user,
        registry=registry,
        llm_provider=llm_provider,
        request=request,
    )


@router.post("/query/stream")
def query_memora_stream(
    payload: RagQueryRequest,
    request: Request,
    company_id: str | None = Query(default=None),
    x_company_id: str | None = Header(default=None, alias="X-Company-ID"),
    current_user: User = Depends(get_current_user),
    registry: RetrievalRegistry = Depends(get_retrieval_registry),
    llm_provider: GroqLLMProvider = Depends(get_llm_provider),
) -> StreamingResponse:
    """Stream an organizational question answer via Server-Sent Events (Riddhita path)."""
    return _run_rag_stream_endpoint(
        payload=payload,
        company_id=company_id,
        x_company_id=x_company_id,
        current_user=current_user,
        registry=registry,
        llm_provider=llm_provider,
        request=request,
    )
