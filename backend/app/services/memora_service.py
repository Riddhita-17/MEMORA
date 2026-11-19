"""Unified KG + Hybrid RAG Question Answering service integrating Purvaja's pipeline."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Iterator

from app.rag.cache import RagAnswerCache, get_rag_cache
from app.rag.context_builder import build_rag_context
from app.rag.generator import clean_answer_formatting, generate_rag_answer
from app.rag.llm_provider import GroqLLMProvider, GroqUnavailableError
from app.rag.prompt import build_rag_prompt
from app.rag.verifier import verify_answer
from app.retrieval.hybrid_retriever import HybridRetriever

logger = logging.getLogger(__name__)

INSUFFICIENT_EVIDENCE_MESSAGE = (
    "I could not verify a sufficiently supported answer from "
    "MEMORA's retrieved knowledge. Please review the sources "
    "or refine your question."
)

GROQ_UNAVAILABLE_FALLBACK_MESSAGE = (
    "Groq answer synthesis is currently unavailable or not configured. "
    "No unverified answer was generated; review the retrieved document evidence "
    "and verified Knowledge Graph facts returned below."
)

GROQ_RATE_LIMIT_FALLBACK_MESSAGE = (
    "Groq answer synthesis is temporarily paused due to rate limits. "
    "MEMORA retrieved the document evidence and verified Knowledge Graph facts below, "
    "but no unverified answer was generated. Please try again in a few moments."
)


def _response_payload(
    *,
    query: str,
    answer: str,
    verified: bool,
    verification_confidence: str,
    verification_reason: str,
    rag_context: dict[str, Any],
    partial_answer: str | None,
    llm_diagnostics: dict[str, Any],
    fallback_used: bool,
    fallback_reason: str | None,
    timings_ms: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Assemble unified response payload compatible with /ask, /query, and React UI."""
    retrieval_diag = rag_context.get("diagnostics") or {}
    merged_timings: dict[str, float] = {}
    raw_retrieval_timings = retrieval_diag.get("timings_ms")
    if isinstance(raw_retrieval_timings, dict):
        for k, v in raw_retrieval_timings.items():
            if isinstance(v, (int, float)):
                merged_timings[str(k)] = round(float(v), 2)
    if isinstance(timings_ms, dict):
        for k, v in timings_ms.items():
            if isinstance(v, (int, float)):
                merged_timings[str(k)] = round(float(v), 2)
    if "retrieval_ms" not in merged_timings:
        if "retrieval_total_ms" in merged_timings:
            merged_timings["retrieval_ms"] = merged_timings["retrieval_total_ms"]
        elif "context_ms" in merged_timings:
            merged_timings["retrieval_ms"] = merged_timings["context_ms"]

    return {
        "query": query,
        "question": query,
        "answer": answer,
        "verified": verified,
        "verification_confidence": verification_confidence,
        "verification_reason": verification_reason,
        "sources": rag_context["sources"],
        "num_sources": rag_context["num_sources"],
        "graph_facts": rag_context["graph_facts"],
        "graph_entities": rag_context["graph_entities"],
        "graph_relationships": rag_context["graph_relationships"],
        "verified_graph_facts": rag_context["verified_graph_facts"],
        "citations": rag_context["citations"],
        "provenance": rag_context["provenance"],
        "partial_answer": partial_answer,
        "answerability": rag_context.get("answerability", "ANSWERABLE"),
        "missing_aspects": rag_context.get("missing_aspects", []),
        "sufficient_evidence": rag_context.get("sufficient_evidence", True),
        "diagnostics": {
            "llm_provider": llm_diagnostics.get("provider", "groq"),
            "llm_model": llm_diagnostics.get("model", "qwen/qwen3.8-27b"),
            "llm_configured": bool(llm_diagnostics.get("configured", False)),
            "llm_available": bool(llm_diagnostics.get("available", False)),
            "rate_limited": bool(llm_diagnostics.get("rate_limited", False)),
            "rate_limit_type": llm_diagnostics.get("rate_limit_type"),
            "retry_after": llm_diagnostics.get("retry_after"),
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
            "graph_backend": retrieval_diag.get("graph_backend"),
            "faiss_available": bool(retrieval_diag.get("faiss_available", False)),
            "bm25_available": bool(retrieval_diag.get("bm25_available", False)),
            "reranker_available": bool(retrieval_diag.get("reranker_available", False)),
            "reranked_applied": bool(retrieval_diag.get("reranked_applied", False)),
            "retrieval_counts": retrieval_diag.get("counts") or {},
            "timings_ms": merged_timings,
        },
    }


def answer_query(
    query: str,
    *,
    hybrid_retriever: HybridRetriever,
    llm_provider: GroqLLMProvider | None = None,
    llm_callable: Callable[[str], str] | None = None,
    vector_top_k: int = 25,
    bm25_top_k: int = 25,
    graph_top_k: int = 15,
    top_k: int = 5,
    use_reranker: bool = True,
    include_review: bool = False,
    company_id: int | str | None = None,
    rag_cache: RagAnswerCache | None = None,
    enable_cache: bool = True,
) -> dict[str, Any]:
    """
    Complete MEMORA Phase 4 KG + Hybrid RAG pipeline.

    Query -> Tenant-isolated Cache Check -> Hybrid Retrieval (FAISS + BM25 + KG)
    -> Unified RAG Context -> Grounded Prompt -> Groq Generation -> Verifier
    -> Safe Provenance Response -> Tenant Cache Store
    """
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Query cannot be empty.")

    cleaned_query = query.strip()

    # 0. Check tenant-isolated RAG answer cache first.
    if enable_cache and company_id is not None:
        cache = rag_cache if rag_cache is not None else get_rag_cache()
        cached_result = cache.get(company_id, cleaned_query, include_review=include_review)
        if cached_result is not None:
            return cached_result

    t_total0 = time.perf_counter()
    t_ret0 = time.perf_counter()

    rag_context = build_rag_context(
        cleaned_query,
        hybrid_retriever=hybrid_retriever,
        vector_top_k=vector_top_k,
        bm25_top_k=bm25_top_k,
        graph_top_k=graph_top_k,
        top_k=top_k,
        use_reranker=use_reranker,
        include_review=include_review,
        company_id=company_id,
    )
    retrieval_ms = (time.perf_counter() - t_ret0) * 1000.0

    if llm_callable is not None:
        effective_llm: Callable[[str], str] | None = llm_callable
        llm_diag = {
            "provider": llm_provider.diagnostics().get("provider", "custom")
            if llm_provider is not None
            else "custom",
            "configured": True,
            "available": True,
            "model": llm_provider.model if llm_provider is not None else "injected-callable",
        }
        llm_ready = True
    elif llm_provider is not None:
        effective_llm = llm_provider
        llm_diag = llm_provider.diagnostics()
        llm_ready = llm_provider.available
    else:
        effective_llm = None
        llm_diag = {
            "provider": "groq",
            "configured": False,
            "available": False,
            "model": "qwen/qwen3.8-27b",
        }
        llm_ready = False

    # 1. Fail safely without inventing answers when zero usable evidence exists.
    if rag_context["num_sources"] == 0 and not rag_context["graph_facts"]:
        zero_ev_payload = _response_payload(
            query=cleaned_query,
            answer=INSUFFICIENT_EVIDENCE_MESSAGE,
            verified=False,
            verification_confidence="LOW",
            verification_reason=(
                "No sufficiently relevant document chunks or Knowledge Graph facts "
                "were retrieved for this question."
            ),
            rag_context=rag_context,
            partial_answer=None,
            llm_diagnostics=llm_diag,
            fallback_used=False,
            fallback_reason=None,
            timings_ms={
                "retrieval_ms": retrieval_ms,
                "total_ms": (time.perf_counter() - t_total0) * 1000.0,
            },
        )
        return zero_ev_payload

    # 2. Degrade cleanly when Groq is unconfigured or unavailable before calling.
    if not llm_ready or effective_llm is None:
        fallback_reason = (
            "Groq API key is not configured or LLM client is unavailable."
        )
        return _response_payload(
            query=cleaned_query,
            answer=GROQ_UNAVAILABLE_FALLBACK_MESSAGE,
            verified=False,
            verification_confidence="LOW",
            verification_reason=(
                "Groq synthesis unavailable; returning retrieved evidence and "
                "Knowledge Graph provenance only."
            ),
            rag_context=rag_context,
            partial_answer=None,
            llm_diagnostics=llm_diag,
            fallback_used=True,
            fallback_reason=fallback_reason,
            timings_ms={
                "retrieval_ms": retrieval_ms,
                "total_ms": (time.perf_counter() - t_total0) * 1000.0,
            },
        )

    # 3. Build grounded prompt including document chunks + verified KG facts.
    t_prompt0 = time.perf_counter()
    rag_prompt = build_rag_prompt(rag_context)
    prompt_ms = (time.perf_counter() - t_prompt0) * 1000.0

    # 4. Generate draft answer via Groq (with mid-request outage fallback).
    t_gen0 = time.perf_counter()
    try:
        draft_answer = generate_rag_answer(rag_prompt, effective_llm)
    except GroqUnavailableError as exc:
        gen_ms = (time.perf_counter() - t_gen0) * 1000.0
        logger.warning("Groq generation unavailable (%s).", exc.category)
        is_rate_limit = (
            exc.category in ("rate_limit", "rate_limit_tpm", "rate_limit_rpm", "quota_exhausted")
            or "rate limit" in str(exc).lower()
        )
        fb_msg = GROQ_UNAVAILABLE_FALLBACK_MESSAGE
        return _response_payload(
            query=cleaned_query,
            answer=fb_msg,
            verified=False,
            verification_confidence="LOW",
            verification_reason=str(exc),
            rag_context=rag_context,
            partial_answer=None,
            llm_diagnostics={
                **llm_diag,
                "available": False,
                "rate_limited": is_rate_limit,
                "rate_limit_type": getattr(exc, "rate_limit_type", None) or exc.category,
                "retry_after": getattr(exc, "retry_after", None),
            },
            fallback_used=True,
            fallback_reason=str(exc),
            timings_ms={
                "retrieval_ms": retrieval_ms,
                "prompt_ms": prompt_ms,
                "generation_ms": gen_ms,
                "verification_ms": 0.0,
                "total_ms": (time.perf_counter() - t_total0) * 1000.0,
            },
        )
    except Exception as exc:
        gen_ms = (time.perf_counter() - t_gen0) * 1000.0
        err_name = type(exc).__name__
        logger.warning("RAG answer generation failed (%s).", err_name)
        is_rate_limit = (
            err_name == "RateLimitError"
            or "rate limit" in str(exc).lower()
        )
        fb_msg = GROQ_UNAVAILABLE_FALLBACK_MESSAGE
        reason = (
            str(exc)
            if is_rate_limit
            else f"Groq generation failed ({err_name}); returning retrieved evidence only."
        )
        return _response_payload(
            query=cleaned_query,
            answer=fb_msg,
            verified=False,
            verification_confidence="LOW",
            verification_reason=reason,
            rag_context=rag_context,
            partial_answer=None,
            llm_diagnostics={
                **llm_diag,
                "available": False,
                "rate_limited": is_rate_limit,
                "rate_limit_type": "rate_limit" if is_rate_limit else None,
            },
            fallback_used=True,
            fallback_reason=reason,
            timings_ms={
                "retrieval_ms": retrieval_ms,
                "prompt_ms": prompt_ms,
                "generation_ms": gen_ms,
                "verification_ms": 0.0,
                "total_ms": (time.perf_counter() - t_total0) * 1000.0,
            },
        )
    gen_ms = (time.perf_counter() - t_gen0) * 1000.0

    # 5. Verify factual support, citation validity, and contextual relevance.
    t_ver0 = time.perf_counter()
    verification = verify_answer(draft_answer, rag_context, effective_llm)
    ver_ms = (time.perf_counter() - t_ver0) * 1000.0
    verified = bool(verification["verified"])
    ver_reason = str(verification["reason"])
    ver_unavailable = ver_reason.startswith("Verification unavailable")
    is_ver_rate_limited = "rate limit" in ver_reason.lower()
    if is_ver_rate_limited:
        llm_diag = {
            **llm_diag,
            "rate_limited": True,
            "rate_limit_type": "rate_limit",
        }

    final_answer = draft_answer if verified else INSUFFICIENT_EVIDENCE_MESSAGE
    partial_answer = None if verified else draft_answer

    result_payload = _response_payload(
        query=cleaned_query,
        answer=final_answer,
        verified=verified,
        verification_confidence=str(verification["confidence"]),
        verification_reason=ver_reason,
        rag_context=rag_context,
        partial_answer=partial_answer,
        llm_diagnostics=llm_diag,
        fallback_used=ver_unavailable,
        fallback_reason=ver_reason if ver_unavailable else None,
        timings_ms={
            "retrieval_ms": retrieval_ms,
            "prompt_ms": prompt_ms,
            "generation_ms": gen_ms,
            "verification_ms": ver_ms,
            "total_ms": (time.perf_counter() - t_total0) * 1000.0,
        },
    )

    # Cache store: ONLY cache when answer was fully verified and not a fallback/unverified response
    if enable_cache and company_id is not None and verified and not ver_unavailable:
        cache = rag_cache if rag_cache is not None else get_rag_cache()
        cache.set(
            company_id,
            cleaned_query,
            result_payload,
            include_review=include_review,
        )

    return result_payload


def stream_answer_query(
    query: str,
    *,
    hybrid_retriever: HybridRetriever,
    llm_provider: GroqLLMProvider | None = None,
    vector_top_k: int = 25,
    bm25_top_k: int = 25,
    graph_top_k: int = 15,
    top_k: int = 5,
    use_reranker: bool = True,
    include_review: bool = False,
    company_id: int | str | None = None,
    rag_cache: RagAnswerCache | None = None,
    enable_cache: bool = True,
) -> Iterator[dict[str, Any]]:
    """
    Stream Ask MEMORA tokens via SSE yielding structured event payloads.

    Events yielded:
    - {"event": "metadata", "data": {...}}
    - {"event": "token", "data": {"token": "..."}}
    - {"event": "verification", "data": {"verified": bool, "confidence": str, "reason": str}}
    - {"event": "done", "data": {...full unified response payload...}}
    """
    if not isinstance(query, str) or not query.strip():
        yield {"event": "error", "data": {"detail": "Query cannot be empty."}}
        return

    cleaned_query = query.strip()

    # 1. Check cache first
    if enable_cache and company_id is not None:
        cache = rag_cache if rag_cache is not None else get_rag_cache()
        cached_result = cache.get(company_id, cleaned_query, include_review=include_review)
        if cached_result is not None:
            yield {
                "event": "metadata",
                "data": {
                    "sources": cached_result["sources"],
                    "num_sources": cached_result["num_sources"],
                    "graph_facts": cached_result["graph_facts"],
                    "citations": cached_result["citations"],
                    "answerability": cached_result.get("answerability", "ANSWERABLE"),
                    "missing_aspects": cached_result.get("missing_aspects", []),
                    "cached": True,
                },
            }
            yield {"event": "token", "data": {"token": cached_result["answer"]}}
            yield {
                "event": "verification",
                "data": {
                    "verified": cached_result["verified"],
                    "confidence": cached_result["verification_confidence"],
                    "reason": cached_result["verification_reason"],
                    "answerability": cached_result.get("answerability", "ANSWERABLE"),
                },
            }
            yield {"event": "done", "data": cached_result}
            return

    t_total0 = time.perf_counter()
    t_ret0 = time.perf_counter()

    # 2. Retrieval
    rag_context = build_rag_context(
        cleaned_query,
        hybrid_retriever=hybrid_retriever,
        vector_top_k=vector_top_k,
        bm25_top_k=bm25_top_k,
        graph_top_k=graph_top_k,
        top_k=top_k,
        use_reranker=use_reranker,
        include_review=include_review,
        company_id=company_id,
    )
    retrieval_ms = (time.perf_counter() - t_ret0) * 1000.0

    yield {
        "event": "metadata",
        "data": {
            "sources": rag_context["sources"],
            "num_sources": rag_context["num_sources"],
            "graph_facts": rag_context["graph_facts"],
            "citations": rag_context["citations"],
            "answerability": rag_context.get("answerability", "ANSWERABLE"),
            "missing_aspects": rag_context.get("missing_aspects", []),
            "cached": False,
        },
    }

    llm_diag = llm_provider.diagnostics() if llm_provider is not None else {
        "provider": "groq",
        "configured": False,
        "available": False,
        "model": "qwen/qwen3.8-27b",
    }
    llm_ready = llm_provider.available if llm_provider is not None else False

    # 3. Handle zero evidence
    if rag_context["num_sources"] == 0 and not rag_context["graph_facts"]:
        payload = _response_payload(
            query=cleaned_query,
            answer=INSUFFICIENT_EVIDENCE_MESSAGE,
            verified=False,
            verification_confidence="LOW",
            verification_reason=(
                "No sufficiently relevant document chunks or Knowledge Graph facts "
                "were retrieved for this question."
            ),
            rag_context=rag_context,
            partial_answer=None,
            llm_diagnostics=llm_diag,
            fallback_used=False,
            fallback_reason=None,
            timings_ms={
                "retrieval_ms": retrieval_ms,
                "total_ms": (time.perf_counter() - t_total0) * 1000.0,
            },
        )
        yield {"event": "token", "data": {"token": INSUFFICIENT_EVIDENCE_MESSAGE}}
        yield {
            "event": "verification",
            "data": {
                "verified": False,
                "confidence": "LOW",
                "reason": "No relevant evidence retrieved.",
                "answerability": "NOT_ANSWERABLE",
            },
        }
        yield {"event": "done", "data": payload}
        return

    # 4. Handle LLM unavailable
    if not llm_ready or llm_provider is None:
        payload = _response_payload(
            query=cleaned_query,
            answer=GROQ_UNAVAILABLE_FALLBACK_MESSAGE,
            verified=False,
            verification_confidence="LOW",
            verification_reason=(
                "Groq synthesis unavailable; returning retrieved evidence and "
                "Knowledge Graph provenance only."
            ),
            rag_context=rag_context,
            partial_answer=None,
            llm_diagnostics=llm_diag,
            fallback_used=True,
            fallback_reason="Groq API key not configured or client unavailable.",
            timings_ms={
                "retrieval_ms": retrieval_ms,
                "total_ms": (time.perf_counter() - t_total0) * 1000.0,
            },
        )
        yield {"event": "token", "data": {"token": GROQ_UNAVAILABLE_FALLBACK_MESSAGE}}
        yield {
            "event": "verification",
            "data": {
                "verified": False,
                "confidence": "LOW",
                "reason": "Groq synthesis unavailable.",
            },
        }
        yield {"event": "done", "data": payload}
        return

    # 5. Build prompt
    t_prompt0 = time.perf_counter()
    rag_prompt = build_rag_prompt(rag_context)
    prompt_ms = (time.perf_counter() - t_prompt0) * 1000.0

    # 6. Stream generation with TTFT tracking and optimized token budget
    t_gen0 = time.perf_counter()
    tokens: list[str] = []
    ttft_ms: float | None = None
    stream_method = getattr(llm_provider, "stream_generate", None)

    try:
        if callable(stream_method):
            for delta in stream_method(rag_prompt, max_tokens=400):
                if ttft_ms is None:
                    ttft_ms = (time.perf_counter() - t_gen0) * 1000.0
                tokens.append(delta)
                yield {"event": "token", "data": {"token": delta}}
            draft_answer = clean_answer_formatting("".join(tokens))
        else:
            draft_answer = generate_rag_answer(rag_prompt, llm_provider)
            ttft_ms = (time.perf_counter() - t_gen0) * 1000.0
            yield {"event": "token", "data": {"token": draft_answer}}
    except Exception as exc:
        gen_ms = (time.perf_counter() - t_gen0) * 1000.0
        err_msg = str(exc)
        is_rate_limit = (
            getattr(exc, "category", "") in (
                "rate_limit",
                "rate_limit_tpm",
                "rate_limit_rpm",
                "quota_exhausted",
            )
            or type(exc).__name__ == "RateLimitError"
            or "rate limit" in err_msg.lower()
        )
        fb_msg = GROQ_UNAVAILABLE_FALLBACK_MESSAGE
        payload = _response_payload(
            query=cleaned_query,
            answer=fb_msg,
            verified=False,
            verification_confidence="LOW",
            verification_reason=err_msg,
            rag_context=rag_context,
            partial_answer=None,
            llm_diagnostics={
                **llm_diag,
                "available": False,
                "rate_limited": is_rate_limit,
                "rate_limit_type": getattr(exc, "rate_limit_type", None)
                or getattr(exc, "category", None)
                or ("rate_limit" if is_rate_limit else None),
                "retry_after": getattr(exc, "retry_after", None),
            },
            fallback_used=True,
            fallback_reason=err_msg,
            timings_ms={
                "retrieval_ms": retrieval_ms,
                "prompt_ms": prompt_ms,
                "generation_ms": gen_ms,
                "verification_ms": 0.0,
                "total_ms": (time.perf_counter() - t_total0) * 1000.0,
            },
        )
        yield {"event": "token", "data": {"token": fb_msg}}
        yield {
            "event": "verification",
            "data": {
                "verified": False,
                "confidence": "LOW",
                "reason": err_msg,
            },
        }
        yield {"event": "done", "data": payload}
        return

    gen_ms = (time.perf_counter() - t_gen0) * 1000.0

    # 7. Verification
    t_ver0 = time.perf_counter()
    verification = verify_answer(draft_answer, rag_context, llm_provider)
    ver_ms = (time.perf_counter() - t_ver0) * 1000.0
    verified = bool(verification["verified"])
    ver_reason = str(verification["reason"])
    ver_unavailable = ver_reason.startswith("Verification unavailable")
    is_ver_rate_limited = "rate limit" in ver_reason.lower()
    if is_ver_rate_limited:
        llm_diag = {
            **llm_diag,
            "rate_limited": True,
            "rate_limit_type": "rate_limit",
        }

    final_answer = draft_answer if verified else INSUFFICIENT_EVIDENCE_MESSAGE
    partial_answer = None if verified else draft_answer

    yield {
        "event": "verification",
        "data": {
            "verified": verified,
            "confidence": str(verification["confidence"]),
            "reason": ver_reason,
            "answerability": rag_context.get("answerability", "ANSWERABLE"),
        },
    }

    timings: dict[str, float] = {
        "retrieval_ms": retrieval_ms,
        "prompt_ms": prompt_ms,
        "generation_ms": gen_ms,
        "ttft_ms": round(ttft_ms or 0.0, 2),
        "verification_ms": ver_ms,
        "total_ms": (time.perf_counter() - t_total0) * 1000.0,
    }

    final_payload = _response_payload(
        query=cleaned_query,
        answer=final_answer,
        verified=verified,
        verification_confidence=str(verification["confidence"]),
        verification_reason=ver_reason,
        rag_context=rag_context,
        partial_answer=partial_answer,
        llm_diagnostics=llm_diag,
        fallback_used=ver_unavailable,
        fallback_reason=ver_reason if ver_unavailable else None,
        timings_ms=timings,
    )

    # Cache store: ONLY cache when answer was fully verified and not a fallback/unverified response
    if enable_cache and company_id is not None and verified and not ver_unavailable:
        cache = rag_cache if rag_cache is not None else get_rag_cache()
        cache.set(
            company_id,
            cleaned_query,
            final_payload,
            include_review=include_review,
        )

    yield {"event": "done", "data": final_payload}
