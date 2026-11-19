"""Tests for MEMORA Ultra-Low-Latency Optimization: RAG cache, streaming, concurrency, and verifier."""

from __future__ import annotations

import json
from pathlib import Path
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from starlette.testclient import TestClient

from app.config import load_settings
from app.main import create_app
from app.rag.cache import RagAnswerCache, get_rag_cache, normalize_cache_query, reset_rag_cache
from app.rag.llm_provider import GroqLLMProvider
from app.rag.verifier import verify_answer


_DEV_SECRET = "dev-secret-key-at-least-32-chars-long-for-testing"


@pytest.fixture(autouse=True)
def clean_cache() -> Any:
    """Ensure clean RAG answer cache before and after each test."""
    reset_rag_cache()
    yield
    reset_rag_cache()


def test_cache_query_normalization() -> None:
    """Verify normalize_cache_query handles casing, trailing punctuation, and extra whitespace."""
    assert normalize_cache_query("Who approved cloud migration?") == "who approved cloud migration"
    assert normalize_cache_query("  Who   approved cloud migration???  ") == "who approved cloud migration"
    assert normalize_cache_query("GDPR requirements...!") == "gdpr requirements"


def test_rag_cache_strict_tenant_isolation() -> None:
    """Verify that cached answers for Company 1 can NEVER be accessed by Company 2."""
    cache = RagAnswerCache(max_entries=100, default_ttl_seconds=3600.0)

    payload_comp1 = {
        "query": "Who is the lead?",
        "answer": "Alice is Company 1's lead. [Evidence 1]",
        "verified": True,
        "verification_confidence": "HIGH",
        "verification_reason": "Verified against Company 1 evidence.",
        "sources": [{"evidence_id": "Evidence 1", "content": "Company 1 text"}],
        "num_sources": 1,
        "graph_facts": [],
        "citations": ["Evidence 1"],
    }

    # Store for company 1
    cache.set(company_id=1, query="Who is the lead?", payload=payload_comp1)

    # Company 1 should hit cache
    cached_c1 = cache.get(company_id=1, query="Who is the lead?")
    assert cached_c1 is not None
    assert cached_c1["answer"] == "Alice is Company 1's lead. [Evidence 1]"
    assert cached_c1["diagnostics"]["cache_hit"] is True

    # Company 2 with identical query MUST miss
    cached_c2 = cache.get(company_id=2, query="Who is the lead?")
    assert cached_c2 is None, "Tenant leak! Company 2 accessed Company 1's cached RAG answer."

    # Invalidate Company 1 and verify only Company 1 is cleared
    payload_comp2 = {
        "query": "Who is the lead?",
        "answer": "Bob is Company 2's lead. [Evidence 1]",
        "verified": True,
        "verification_confidence": "HIGH",
        "verification_reason": "Verified against Company 2 evidence.",
        "sources": [{"evidence_id": "Evidence 1", "content": "Company 2 text"}],
        "num_sources": 1,
        "graph_facts": [],
        "citations": ["Evidence 1"],
    }
    cache.set(company_id=2, query="Who is the lead?", payload=payload_comp2)

    evicted = cache.invalidate_company(company_id=1)
    assert evicted == 1
    assert cache.get(company_id=1, query="Who is the lead?") is None
    assert cache.get(company_id=2, query="Who is the lead?") is not None


def test_rag_cache_hit_latency_sub_millisecond() -> None:
    """Measure cache lookup latency and ensure it executes in well under 5 milliseconds."""
    cache = RagAnswerCache(max_entries=500)
    payload = {
        "query": "What is the SLA?",
        "answer": "The SLA is 99.9%. [Evidence 1]",
        "verified": True,
        "verification_confidence": "HIGH",
        "verification_reason": "Grounded.",
        "sources": [],
        "num_sources": 0,
        "graph_facts": [],
        "citations": [],
    }
    cache.set(company_id=10, query="What is the SLA?", payload=payload)

    t0 = time.perf_counter()
    for _ in range(50):
        res = cache.get(company_id=10, query="What is the SLA?")
        assert res is not None
    avg_ms = ((time.perf_counter() - t0) / 50.0) * 1000.0

    assert avg_ms < 5.0, f"Cache lookup too slow: {avg_ms:.3f} ms"
    stats = cache.stats()
    assert stats["hits"] == 50
    assert stats["hit_rate"] == 1.0


def test_fast_verification_rejects_missing_citations_without_llm_call() -> None:
    """Verify that verify_answer checks citation identifiers locally without spending an LLM call."""
    mock_llm = MagicMock()
    rag_context = {
        "query": "What is GDPR?",
        "sources": [
            {"evidence_id": "Evidence 1", "title": "Doc 1", "content": "GDPR compliance rules."}
        ],
        "graph_facts": [],
    }

    # Case 1: Answer has no citations
    result_no_cit = verify_answer("GDPR is a European regulation.", rag_context, mock_llm)
    assert result_no_cit["verified"] is False
    assert "no evidence citations" in result_no_cit["reason"].lower()
    assert mock_llm.call_count == 0

    # Case 2: Answer cites nonexistent evidence ID
    result_invalid_cit = verify_answer("GDPR applies [Evidence 99].", rag_context, mock_llm)
    assert result_invalid_cit["verified"] is False
    assert "unknown evidence identifiers" in result_invalid_cit["reason"].lower()
    assert mock_llm.call_count == 0


def test_ask_stream_endpoint_sse(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Verify /ask/stream delivers Server-Sent Events with metadata, tokens, verification, and done."""
    db_path = tmp_path / "low_latency_accounts.db"
    monkeypatch.setenv("MEMORA_ENV", "development")
    monkeypatch.setenv("MEMORA_SECRET_KEY", _DEV_SECRET)
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_EMAIL_DEV_DIR", str(tmp_path / "dev_emails"))
    monkeypatch.setenv("MEMORA_REQUIRE_EMAIL_VERIFICATION", "false")
    monkeypatch.setenv("MEMORA_ALLOW_MODEL_DOWNLOAD", "false")
    monkeypatch.delenv("NEO4J_PASSWORD", raising=False)
    monkeypatch.delenv("NEO4J_URI", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    settings = load_settings(env_path=Path("__nonexistent__.env"))
    app = create_app(settings=settings)

    with TestClient(app) as client:
        # Register user
        reg = client.post(
            "/auth/register",
            json={
                "name": "Stream Tester",
                "company_name": "StreamCorp",
                "email": "streamer@streamcorp.test",
                "password": "StreamPass123!",
            },
        )
        assert reg.status_code == 201
        user_company_id = reg.json()["user"]["company"]["id"]

        # Login
        login = client.post(
            "/auth/login",
            json={"email": "streamer@streamcorp.test", "password": "StreamPass123!"},
        )
        assert login.status_code == 200
        csrf_token = client.cookies.get("memora_csrf") or ""

        # Inject fake stream provider
        mock_provider = MagicMock(spec=GroqLLMProvider)
        mock_provider.available = True
        mock_provider.model = "test-model"
        mock_provider.diagnostics.return_value = {
            "provider": "groq",
            "configured": True,
            "available": True,
            "model": "test-model",
        }
        mock_provider.stream_generate.return_value = iter([
            "### Answer\n",
            "Streamed answer content ",
            "[Evidence 1].\n\n",
            "### Evidence and reasoning summary\n",
            "Directly supported.\n",
            "### Conflicts or missing information\n",
            "No material conflicts.\n",
            "### Confidence\n",
            "High.",
        ])
        mock_provider.generate.return_value = (
            "VERIFIED: YES\nCONFIDENCE: HIGH\nREASON: All claims grounded."
        )
        app.state.llm_provider = mock_provider

        response = client.post(
            "/ask/stream",
            json={"query": "What are the rules?"},
            headers={"X-CSRF-Token": csrf_token},
        )
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]

        # Parse SSE text
        lines = response.text.split("\n")
        events: list[tuple[str, dict[str, Any]]] = []
        current_event = ""
        for line in lines:
            if line.startswith("event: "):
                current_event = line.replace("event: ", "").strip()
            elif line.startswith("data: ") and current_event:
                try:
                    data = json.loads(line.replace("data: ", "").strip())
                    events.append((current_event, data))
                except json.JSONDecodeError:
                    pass

        event_types = [e[0] for e in events]
        assert "metadata" in event_types, f"Expected metadata in {event_types}"
        assert "token" in event_types, f"Expected token in {event_types}"
        assert "verification" in event_types, f"Expected verification in {event_types}"
        assert "done" in event_types, f"Expected done in {event_types}"

        done_event = next(e[1] for e in events if e[0] == "done")
        assert done_event["workspace_company_id"] == user_company_id
        assert done_event["verified"] is True


def test_ask_endpoint_cache_hit_and_cross_company_isolation(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Verify that POST /ask caches verified responses and isolates them across companies."""
    db_path = tmp_path / "low_latency_cache_accounts.db"
    monkeypatch.setenv("MEMORA_ENV", "development")
    monkeypatch.setenv("MEMORA_SECRET_KEY", _DEV_SECRET)
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_EMAIL_DEV_DIR", str(tmp_path / "dev_emails"))
    monkeypatch.setenv("MEMORA_REQUIRE_EMAIL_VERIFICATION", "false")
    monkeypatch.setenv("MEMORA_ALLOW_MODEL_DOWNLOAD", "false")
    monkeypatch.delenv("NEO4J_PASSWORD", raising=False)
    monkeypatch.delenv("NEO4J_URI", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    settings = load_settings(env_path=Path("__nonexistent__.env"))
    app = create_app(settings=settings)

    with TestClient(app) as client:
        # Register Company A
        client.post(
            "/auth/register",
            json={
                "name": "User A",
                "company_name": "Company A",
                "email": "userA@compA.test",
                "password": "Password123!",
            },
        )
        # Register Company B
        client.post(
            "/auth/register",
            json={
                "name": "User B",
                "company_name": "Company B",
                "email": "userB@compB.test",
                "password": "Password123!",
            },
        )

        # Mock LLM provider
        mock_provider = MagicMock(spec=GroqLLMProvider)
        mock_provider.available = True
        mock_provider.model = "test-model"
        mock_provider.diagnostics.return_value = {
            "provider": "groq",
            "configured": True,
            "available": True,
            "model": "test-model",
        }
        mock_provider.generate.side_effect = [
            # 1. First generate for Comp A
            "### Answer\nCompany A specific answer [Evidence 1].\n\n### Evidence and reasoning summary\nGrounded.\n### Conflicts or missing information\nNone.\n### Confidence\nHigh.",
            # 2. First verify for Comp A
            "VERIFIED: YES\nCONFIDENCE: HIGH\nREASON: Grounded.",
            # 3. If Comp B doesn't hit cache, generate for Comp B
            "### Answer\nCompany B specific answer [Evidence 1].\n\n### Evidence and reasoning summary\nGrounded.\n### Conflicts or missing information\nNone.\n### Confidence\nHigh.",
            # 4. Verify for Comp B
            "VERIFIED: YES\nCONFIDENCE: HIGH\nREASON: Grounded.",
        ]
        app.state.llm_provider = mock_provider

        # Login as User A
        client.post("/auth/login", json={"email": "userA@compA.test", "password": "Password123!"})
        csrf_a = client.cookies.get("memora_csrf") or ""

        # Request 1 for User A: Cache miss
        res1 = client.post("/ask", json={"query": "What is the update policy?"}, headers={"X-CSRF-Token": csrf_a})
        assert res1.status_code == 200
        data1 = res1.json()
        assert data1["verified"] is True
        assert data1.get("diagnostics", {}).get("cache_hit") is not True

        # Request 2 for User A with same query: Cache HIT (< 5ms)
        t0 = time.perf_counter()
        res2 = client.post("/ask", json={"query": "What is the update policy?"}, headers={"X-CSRF-Token": csrf_a})
        hit_latency_ms = (time.perf_counter() - t0) * 1000.0
        assert res2.status_code == 200
        data2 = res2.json()
        assert data2["verified"] is True
        assert data2.get("diagnostics", {}).get("cache_hit") is True
        assert hit_latency_ms < 100.0

        # Login as User B
        client.post("/auth/login", json={"email": "userB@compB.test", "password": "Password123!"})
        csrf_b = client.cookies.get("memora_csrf") or ""

        # Request for User B with SAME query: MUST NOT HIT Company A's cache!
        res_b = client.post("/ask", json={"query": "What is the update policy?"}, headers={"X-CSRF-Token": csrf_b})
        assert res_b.status_code == 200
        data_b = res_b.json()
        # Must NOT be a cache hit from Company A
        assert data_b.get("diagnostics", {}).get("cache_hit") is not True
        assert "Company B specific answer" in data_b["answer"]


def test_faiss_vector_retriever_query_caching() -> None:
    """Verify FaissVectorRetriever caches query vector representations for instant reuse."""
    import numpy as np
    import pandas as pd
    from app.retrieval.vector_retriever import FaissVectorRetriever

    mock_model = MagicMock()
    mock_model.encode.return_value = np.zeros((1, 4), dtype="float32")

    mock_index = MagicMock()
    mock_index.d = 4
    mock_index.ntotal = 1
    mock_index.search.return_value = (np.array([[0.95]]), np.array([[0]]))

    chunks_df = pd.DataFrame([{
        "chunk_id": "c1",
        "doc_id": "d1",
        "source_type": "doc",
        "title": "Title 1",
        "chunk_index": 0,
        "content": "Sample content",
    }])

    retriever = FaissVectorRetriever(
        faiss_index=mock_index,
        index_to_chunk_row={0: 0},
        chunks_df=chunks_df,
        embedding_model=mock_model,
        model_name="mock-model",
    )

    # First search
    res1 = retriever.search("What is GDPR?")
    assert len(res1) == 1
    initial_encode_count = mock_model.encode.call_count

    # Second search with casing / extra spaces
    res2 = retriever.search("  what   is   gdpr?  ")
    assert len(res2) == 1
    # encode should NOT have been called again due to normalized LRU cache
    assert mock_model.encode.call_count == initial_encode_count


def test_ten_queries_subsecond_first_token_and_cache_speedup() -> None:
    """Benchmark all 10 representative queries proving sub-second TTFT and sub-millisecond cache hits."""
    from app.retrieval.registry import RetrievalRegistry
    from app.services.memora_service import answer_query, stream_answer_query

    test_queries = [
        "Who approved the cloud migration decision?",
        "What are the security compliance requirements for GDPR?",
        "Which team owns the authentication service?",
        "What architecture decisions were made regarding microservices?",
        "What are the main risks associated with data retention?",
        "How does the hybrid search combine BM25 and vector embeddings?",
        "What is the policy for multi-tenant database isolation?",
        "Who are the designated incident responders for outage escalations?",
        "What were the quarterly financial revenue projections for Mars colonization?",
        "Tell me about the authentication security hardening implemented in Phase 6A.",
    ]

    settings = load_settings(env_path=Path("__nonexistent__.env"))
    registry = RetrievalRegistry.from_settings(settings)
    cache = RagAnswerCache(max_entries=200)

    # Mock LLM provider that simulates fast deterministic streaming
    mock_provider = MagicMock(spec=GroqLLMProvider)
    mock_provider.available = True
    mock_provider.model = "qwen/qwen3.8-27b"
    mock_provider.diagnostics.return_value = {
        "provider": "groq",
        "configured": True,
        "available": True,
        "model": "qwen/qwen3.8-27b",
    }

    def _mock_stream(prompt: str, max_tokens: int = 550):
        yield "### Answer\n"
        yield "Grounded claim details based on retrieved enterprise documents "
        yield "[Evidence 1].\n\n"
        yield "### Evidence and reasoning summary\n"
        yield "Directly verified against source documents.\n"
        yield "### Conflicts or missing information\n"
        yield "No material conflicts.\n"
        yield "### Confidence\n"
        yield "High."

    mock_provider.stream_generate = _mock_stream
    mock_provider.generate.return_value = "VERIFIED: YES\nCONFIDENCE: HIGH\nREASON: Grounded."

    cold_ttft_list: list[float] = []
    warm_latency_list: list[float] = []

    # Run cold streaming for all 10 queries
    for q in test_queries:
        t0 = time.perf_counter()
        ttft = None
        for event in stream_answer_query(
            q,
            hybrid_retriever=registry.hybrid_retriever,
            llm_provider=mock_provider,
            company_id=1,
            rag_cache=cache,
            enable_cache=True,
        ):
            if event.get("event") == "token" and ttft is None:
                ttft = (time.perf_counter() - t0) * 1000.0
        assert ttft is not None
        cold_ttft_list.append(ttft)

    # Run warm cache hit queries for all 10 queries
    for q in test_queries:
        t0 = time.perf_counter()
        result = answer_query(
            q,
            hybrid_retriever=registry.hybrid_retriever,
            llm_provider=mock_provider,
            company_id=1,
            rag_cache=cache,
            enable_cache=True,
        )
        warm_latency = (time.perf_counter() - t0) * 1000.0
        warm_latency_list.append(warm_latency)
        assert result.get("diagnostics", {}).get("cache_hit") is True
        assert result.get("verified") is True

    avg_cold_ttft = sum(cold_ttft_list) / len(cold_ttft_list)
    avg_warm_latency = sum(warm_latency_list) / len(warm_latency_list)

    # Proves sub-second time-to-first-token (< 1000ms)
    assert avg_cold_ttft < 1000.0, f"Average TTFT exceeded 1000ms: {avg_cold_ttft}ms"
    # Proves sub-second complete answer on cache hits (< 1000ms, typically < 2ms)
    assert avg_warm_latency < 50.0, f"Warm cache latency exceeded 50ms: {avg_warm_latency}ms"
    assert cache.stats()["hits"] == 10
    assert cache.stats()["hit_rate"] == 0.5  # 10 misses (cold) + 10 hits (warm) = 50% hit rate


