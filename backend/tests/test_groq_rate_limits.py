"""Unit and integration tests for Groq rate limit handling, token budgets, and cache safety."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from groq import RateLimitError

from app.rag.cache import RagAnswerCache, reset_rag_cache
from app.rag.llm_provider import (
    GroqLLMProvider,
    GroqUnavailableError,
    _parse_rate_limit_wait,
    _parse_time_string,
)
from app.rag.verifier import _format_evidence, verify_answer
from app.services.memora_service import (
    GROQ_RATE_LIMIT_FALLBACK_MESSAGE,
    GROQ_UNAVAILABLE_FALLBACK_MESSAGE,
    answer_query,
    stream_answer_query,
)


@pytest.fixture(autouse=True)
def clean_cache() -> Any:
    reset_rag_cache()
    yield
    reset_rag_cache()


def _make_rate_limit_error(
    message: str = "Rate limit reached",
    headers: dict[str, str] | None = None,
) -> RateLimitError:
    """Helper to construct a realistic RateLimitError with mock response headers."""
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    resp = httpx.Response(status_code=429, headers=headers or {}, request=req)
    return RateLimitError(
        message=message,
        response=resp,
        body=None,
    )


def test_parse_time_string() -> None:
    """Verify parsing various Groq time string representations."""
    assert _parse_time_string("134ms") == pytest.approx(0.134, rel=1e-3)
    assert _parse_time_string("500ms") == pytest.approx(0.5, rel=1e-3)
    assert _parse_time_string("1.5s") == pytest.approx(1.5, rel=1e-3)
    assert _parse_time_string("2s") == pytest.approx(2.0, rel=1e-3)
    assert _parse_time_string("2m52.8s") == pytest.approx(172.8, rel=1e-3)
    assert _parse_time_string("2.5") == pytest.approx(2.5, rel=1e-3)
    assert _parse_time_string(3.0) == pytest.approx(3.0, rel=1e-3)
    assert _parse_time_string(None) is None
    assert _parse_time_string("") is None
    assert _parse_time_string("invalid") is None


def test_parse_rate_limit_wait_quota_exhausted() -> None:
    """Verify daily and quota exhaustion fast-fails immediately."""
    exc1 = _make_rate_limit_error("Tokens per day (TPD) limit exceeded.")
    fast_fail1, wait1, cat1 = _parse_rate_limit_wait(exc1)
    assert fast_fail1 is True
    assert wait1 is None
    assert cat1 == "quota_exhausted"

    exc2 = _make_rate_limit_error("Daily limit reached for organization.")
    fast_fail2, wait2, cat2 = _parse_rate_limit_wait(exc2)
    assert fast_fail2 is True
    assert wait2 is None
    assert cat2 == "quota_exhausted"


def test_parse_rate_limit_wait_short_reset_with_jitter() -> None:
    """Verify short reset times get bounded wait with jitter."""
    exc = _make_rate_limit_error(
        "Rate limit reached for requests per minute (RPM)",
        headers={"retry-after": "0.5"},
    )
    fast_fail, wait, cat = _parse_rate_limit_wait(exc)
    assert fast_fail is False
    assert wait is not None
    assert 0.5 <= wait <= 1.0
    assert cat == "rate_limit_rpm"

    # Reset tokens header
    exc_tpm = _make_rate_limit_error(
        "Rate limit reached",
        headers={"x-ratelimit-reset-tokens": "134ms"},
    )
    fast_fail_tpm, wait_tpm, cat_tpm = _parse_rate_limit_wait(exc_tpm)
    assert fast_fail_tpm is False
    assert wait_tpm is not None
    assert 0.1 <= wait_tpm <= 0.6
    assert cat_tpm == "rate_limit_tpm"


def test_parse_rate_limit_wait_hard_limit_fast_fails() -> None:
    """Verify waits > 5.0s fast-fail to prevent hanging user requests."""
    exc = _make_rate_limit_error(
        "Rate limit exceeded",
        headers={"retry-after": "25.0"},
    )
    fast_fail, wait, cat = _parse_rate_limit_wait(exc)
    assert fast_fail is True
    assert wait == pytest.approx(25.0)


def test_generate_rate_limit_fast_fails_on_quota() -> None:
    """Verify provider does not retry on quota exhaustion."""
    mock_client = MagicMock()
    mock_client.chat.completions.create.side_effect = _make_rate_limit_error(
        "Tokens per day (TPD) quota exhausted."
    )
    sleep_calls: list[float] = []

    provider = GroqLLMProvider(
        client=mock_client,
        max_attempts=3,
        sleep_fn=sleep_calls.append,
    )

    with pytest.raises(GroqUnavailableError) as exc_info:
        provider.generate("test prompt")

    assert exc_info.value.category == "rate_limit"
    assert exc_info.value.rate_limit_type == "quota_exhausted"
    # Called exactly once, zero sleeps
    assert mock_client.chat.completions.create.call_count == 1
    assert len(sleep_calls) == 0


def test_generate_rate_limit_retry_and_succeed() -> None:
    """Verify provider retries on short retryable rate limits and succeeds."""
    mock_client = MagicMock()
    mock_resp = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="Synthesized answer."))]
    )
    mock_client.chat.completions.create.side_effect = [
        _make_rate_limit_error("Rate limit reached", headers={"retry-after": "0.2"}),
        mock_resp,
    ]
    sleep_calls: list[float] = []

    provider = GroqLLMProvider(
        client=mock_client,
        max_attempts=2,
        sleep_fn=sleep_calls.append,
    )

    result = provider.generate("test prompt")
    assert result == "Synthesized answer."
    assert mock_client.chat.completions.create.call_count == 2
    assert len(sleep_calls) == 1
    assert 0.2 <= sleep_calls[0] <= 0.7


def test_generate_hard_rate_limit_fast_fails_without_sleep() -> None:
    """Verify provider fast-fails on rate limit wait > 5.0s without sleeping."""
    mock_client = MagicMock()
    mock_client.chat.completions.create.side_effect = _make_rate_limit_error(
        "Rate limit reached", headers={"retry-after": "30"}
    )
    sleep_calls: list[float] = []

    provider = GroqLLMProvider(
        client=mock_client,
        max_attempts=2,
        sleep_fn=sleep_calls.append,
    )

    with pytest.raises(GroqUnavailableError) as exc_info:
        provider.generate("test prompt")

    assert exc_info.value.retry_after == pytest.approx(30.0)
    assert mock_client.chat.completions.create.call_count == 1
    assert len(sleep_calls) == 0


def test_stream_generate_rate_limit_retry_and_succeed() -> None:
    """Verify stream_generate retries on short rate limit and streams tokens."""
    mock_client = MagicMock()
    chunk1 = SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="Hello "))])
    chunk2 = SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="world!"))])

    mock_client.chat.completions.create.side_effect = [
        _make_rate_limit_error(
            "Rate limit reached",
            headers={"x-ratelimit-reset-tokens": "100ms"},
        ),
        [chunk1, chunk2],
    ]
    sleep_calls: list[float] = []

    provider = GroqLLMProvider(
        client=mock_client,
        sleep_fn=sleep_calls.append,
    )

    deltas = list(provider.stream_generate("test prompt"))
    assert deltas == ["Hello ", "world!"]
    assert mock_client.chat.completions.create.call_count == 2
    assert len(sleep_calls) == 1


def test_verifier_token_budget_evidence_filtering() -> None:
    """Verify _format_evidence excludes uncited evidence chunks and uncited graph facts."""
    rag_context = {
        "query": "What is the policy?",
        "sources": [
            {
                "evidence_id": "Evidence 1",
                "title": "Policy Document",
                "content": "Full policy content chunk 1.",
            },
            {
                "evidence_id": "Evidence 2",
                "title": "Unrelated Document",
                "content": "Unrelated content chunk 2.",
            },
            {
                "evidence_id": "Evidence 3",
                "title": "Another Unrelated",
                "content": "Unrelated content chunk 3.",
            },
            {
                "evidence_id": "Evidence 4",
                "title": "Fourth Unrelated",
                "content": "Unrelated content chunk 4.",
            },
        ],
        "graph_facts": [
            {
                "graph_fact_id": "Graph Fact 1",
                "source": "Alice",
                "relationship": "leads",
                "target": "Policy",
                "evidence": "Alice is leader.",
            },
            {
                "graph_fact_id": "Graph Fact 2",
                "source": "Bob",
                "relationship": "manages",
                "target": "Infra",
                "evidence": "Bob manages infra.",
            },
        ],
    }

    # When answer cites only Evidence 1, evidence chunks > 3 and uncited graph facts are excluded
    formatted = _format_evidence(
        rag_context,
        cited_evidence_ids={"Evidence 1"},
        cited_graph_ids=set(),
    )
    assert "[Evidence 1]" in formatted
    assert "[Evidence 2]" in formatted
    assert "[Evidence 3]" in formatted
    assert "[Evidence 4]" not in formatted
    assert "[Graph Fact 1]" not in formatted
    assert "[Graph Fact 2]" not in formatted


def test_zero_evidence_and_rate_limited_answers_never_cached() -> None:
    """Verify failed, zero-evidence, or unverified responses are never stored in cache."""
    cache = RagAnswerCache(max_entries=50)

    mock_retriever = MagicMock()
    mock_retriever.retrieve.return_value = {
        "documents": [],
        "graph_facts": [],
        "entities": [],
        "relationships": [],
        "verified_graph_facts": [],
        "provenance": [],
        "diagnostics": {"counts": {}},
    }

    # Zero evidence query
    mock_retriever.search.return_value = {
        "results": [],
        "graph_facts": [],
        "graph_entities": [],
        "graph_relationships": [],
        "verified_graph_facts": [],
        "diagnostics": {"counts": {}},
    }
    res_zero = answer_query(
        "Unknown query",
        hybrid_retriever=mock_retriever,
        llm_callable=lambda p: "Draft answer [Evidence 1]",
        company_id=1,
        rag_cache=cache,
        enable_cache=True,
    )
    assert res_zero["verified"] is False
    # Cache must be completely empty!
    assert cache.get(1, "Unknown query") is None

    # Now with evidence, but LLM raises rate limit
    mock_retriever.search.return_value = {
        "results": [
            {
                "evidence_id": "Evidence 1",
                "doc_id": "DOC-1",
                "chunk_id": "CHUNK-1",
                "content": "Evidence text",
                "title": "Doc 1",
            }
        ],
        "graph_facts": [],
        "graph_entities": [],
        "graph_relationships": [],
        "verified_graph_facts": [],
        "diagnostics": {"counts": {"faiss": 1}},
    }

    def failing_llm(p: str) -> str:
        raise GroqUnavailableError("Groq rate limit exceeded.", category="rate_limit")

    res_rl = answer_query(
        "Valid query",
        hybrid_retriever=mock_retriever,
        llm_callable=failing_llm,
        company_id=1,
        rag_cache=cache,
        enable_cache=True,
    )
    assert res_rl["verified"] is False
    assert res_rl["diagnostics"]["rate_limited"] is True
    assert res_rl["answer"] == GROQ_UNAVAILABLE_FALLBACK_MESSAGE
    # Cache must still be completely empty!
    assert cache.get(1, "Valid query") is None


def test_stream_service_rate_limit_diagnostics_and_no_cache() -> None:
    """Verify stream_answer_query handles rate limit with diagnostic flags and never caches."""
    cache = RagAnswerCache(max_entries=50)

    mock_retriever = MagicMock()
    mock_retriever.search.return_value = {
        "results": [
            {
                "evidence_id": "Evidence 1",
                "doc_id": "DOC-1",
                "chunk_id": "CHUNK-1",
                "content": "Doc content",
                "title": "Doc 1",
            }
        ],
        "graph_facts": [],
        "graph_entities": [],
        "graph_relationships": [],
        "verified_graph_facts": [],
        "diagnostics": {"counts": {}},
    }

    mock_llm_provider = MagicMock()
    mock_llm_provider.available = True
    mock_llm_provider.diagnostics.return_value = {
        "provider": "groq",
        "configured": True,
        "available": True,
        "model": "qwen/qwen3.8-27b",
    }
    mock_llm_provider.stream_generate.side_effect = GroqUnavailableError(
        "Groq rate limit exceeded. Please try again shortly.",
        category="rate_limit_tpm",
        retry_after=0.15,
        rate_limit_type="rate_limit_tpm",
    )

    events = list(
        stream_answer_query(
            "Test query",
            hybrid_retriever=mock_retriever,
            llm_provider=mock_llm_provider,
            company_id=1,
            rag_cache=cache,
            enable_cache=True,
        )
    )

    done_event = next(e for e in events if e.get("event") == "done")
    data = done_event["data"]

    assert data["verified"] is False
    assert data["diagnostics"]["rate_limited"] is True
    assert data["diagnostics"]["rate_limit_type"] == "rate_limit_tpm"
    assert data["answer"] == GROQ_UNAVAILABLE_FALLBACK_MESSAGE
    assert len(data["sources"]) == 1

    # Verify no cache entry
    assert cache.get(1, "Test query") is None
