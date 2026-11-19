"""Phase 4 tests for KG-grounded RAG context, prompt, Groq generation, verifier, and /ask + /query."""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from groq import APIConnectionError, APIStatusError, AuthenticationError, RateLimitError

from app.config import load_settings
from app.main import create_app
from app.rag.context_builder import build_rag_context
from app.rag.generator import clean_answer_formatting, generate_rag_answer
from app.rag.llm_provider import GroqLLMProvider, GroqUnavailableError
from app.rag.prompt import build_rag_prompt
from app.rag.verifier import _validate_citations, verify_answer
from app.retrieval.registry import RetrievalRegistry
from app.services.memora_service import (
    GROQ_UNAVAILABLE_FALLBACK_MESSAGE,
    INSUFFICIENT_EVIDENCE_MESSAGE,
    answer_query,
)

_DEV_SECRET = "dev-phase4-secret-key-at-least-32-chars-long"


class _FakeCompletions:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        prompt = kwargs["messages"][0]["content"]
        text = self._handler(prompt, len(self.calls))
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=text))]
        )


class _FakeGroqClient:
    def __init__(self, handler) -> None:
        self.completions = _FakeCompletions(handler)
        self.chat = SimpleNamespace(completions=self.completions)


def _build_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    db_path = tmp_path / "phase4_accounts.db"
    monkeypatch.setenv("MEMORA_ENV", "development")
    monkeypatch.setenv("MEMORA_SECRET_KEY", _DEV_SECRET)
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_EMAIL_DEV_DIR", str(tmp_path / "dev_emails"))
    monkeypatch.setenv("MEMORA_REQUIRE_EMAIL_VERIFICATION", "false")
    monkeypatch.setenv("MEMORA_ALLOW_MODEL_DOWNLOAD", "false")
    monkeypatch.delenv("NEO4J_PASSWORD", raising=False)
    monkeypatch.delenv("NEO4J_URI", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    return load_settings(env_path=Path("__nonexistent__.env"))


@pytest.fixture(scope="module")
def shared_retrieval_registry() -> RetrievalRegistry:
    """Load real Phase 3 RetrievalRegistry once across pure Phase 4 service/RAG unit tests."""
    settings = load_settings(env_path=Path("__nonexistent__.env"))
    reg = RetrievalRegistry.from_settings(settings)
    yield reg
    reg.close()


def test_document_evidence_question_grounded_answer(
    shared_retrieval_registry: RetrievalRegistry,
) -> None:
    """Verify questions answered from document chunks preserve doc_id/chunk_id and pass verification."""
    captured_prompts: list[str] = []

    def handler(prompt: str, call_idx: int) -> str:
        captured_prompts.append(prompt)
        if "VERIFICATION" in prompt.upper() or "ANSWER TO VERIFY" in prompt:
            return (
                "VERIFIED: YES\n"
                "CONFIDENCE: HIGH\n"
                "REASON: All document claims are cited via [Evidence 1] and grounded."
            )
        assert "[Evidence 1]" in prompt
        assert "Document ID:" in prompt
        assert "Chunk ID:" in prompt
        return (
            "### Answer\n"
            "API contract verification and ingress steps are documented in the retrieved runbook [Evidence 1].\n\n"
            "### Confidence\n"
            "High — directly supported by [Evidence 1]."
        )

    provider = GroqLLMProvider(
        api_key="gsk_fake_test_key_for_unit_test",
        client=_FakeGroqClient(handler),
    )

    result = answer_query(
        "How does API contract verification work for ingress?",
        hybrid_retriever=shared_retrieval_registry.hybrid_retriever,
        llm_provider=provider,
        top_k=5,
    )

    assert len(captured_prompts) == 2
    assert result["verified"] is True
    assert result["verification_confidence"] == "HIGH"
    assert "[Evidence 1]" in result["answer"]
    assert result["partial_answer"] is None
    assert result["num_sources"] > 0
    assert result["sources"][0]["doc_id"]
    assert result["sources"][0]["chunk_id"]
    assert result["provenance"]["doc_ids"]
    assert result["provenance"]["chunk_ids"]
    assert any(
        cit["doc_id"] == result["sources"][0]["doc_id"]
        and cit["chunk_id"] == result["sources"][0]["chunk_id"]
        for cit in result["citations"]
    )


def test_graph_evidence_only_question_and_provenance() -> None:
    """Verify graph-only retrieval results build grounded [Evidence 1] + [Graph Fact 1] context."""

    class _GraphOnlyHybridRetriever:
        chunk_lookup = {}

        def search(self, query: str, **kwargs) -> dict[str, Any]:
            return {
                "query": query,
                "topics": ["CUSTOMER_COMMUNICATION", "RESPONSIBILITY"],
                "results": [],
                "vector_results": [],
                "bm25_results": [],
                "graph_entities": [
                    {
                        "entity_id": "E002",
                        "canonical_name": "Support",
                        "entity_type": "DEPARTMENT",
                        "validation_status": "ACCEPT",
                        "source_doc_id": "dsid_0b129c86cc6240b088a137d6634eef25",
                    }
                ],
                "graph_relationships": [
                    {
                        "relationship_id": "R002",
                        "source_entity_id": "E002",
                        "source": "Support",
                        "relationship": "OWNS",
                        "target_entity_id": "",
                        "target": "customer updates in the SUP ticket for Hosted/self-serve",
                        "validation_status": "ACCEPT",
                        "source_document": "Incident Comms Runbook",
                        "source_doc_id": "dsid_0b129c86cc6240b088a137d6634eef25",
                        "source_chunk_id": "dsid_0b129c86cc6240b088a137d6634eef25_chunk_3",
                        "evidence": "Hosted/self-serve: Support owns customer updates in the SUP ticket.",
                        "confidence": "HIGH",
                        "graph_backend": "networkx_fallback",
                    }
                ],
                "verified_graph_facts": [
                    {
                        "relationship_id": "R002",
                        "source_entity_id": "E002",
                        "source": "Support",
                        "relationship": "OWNS",
                        "target_entity_id": "",
                        "target": "customer updates in the SUP ticket for Hosted/self-serve",
                        "validation_status": "ACCEPT",
                        "source_document": "Incident Comms Runbook",
                        "source_doc_id": "dsid_0b129c86cc6240b088a137d6634eef25",
                        "source_chunk_id": "dsid_0b129c86cc6240b088a137d6634eef25_chunk_3",
                        "evidence": "Hosted/self-serve: Support owns customer updates in the SUP ticket.",
                        "confidence": "HIGH",
                        "graph_backend": "networkx_fallback",
                    }
                ],
                "citations": [],
                "diagnostics": {
                    "graph_backend": "networkx_fallback",
                    "faiss_available": False,
                    "bm25_available": False,
                    "reranker_available": False,
                    "reranked_applied": False,
                    "counts": {"graph_relationships": 1, "verified_graph_facts": 1},
                },
            }

    def handler(prompt: str) -> str:
        if "ANSWER TO VERIFY" in prompt:
            assert "[Graph Fact 1]" in prompt
            return (
                "VERIFIED: YES\n"
                "CONFIDENCE: HIGH\n"
                "REASON: Claim matches verified Knowledge Graph triple R002."
            )
        assert "VERIFIED KNOWLEDGE GRAPH FACTS:" in prompt
        assert "Relationship ID: R002" in prompt
        assert "Source Entity ID: E002" in prompt
        return (
            "Support owns hosted/self-serve customer updates in the SUP ticket "
            "[Graph Fact 1] [Evidence 1]."
        )

    result = answer_query(
        "Who owns hosted customer updates?",
        hybrid_retriever=_GraphOnlyHybridRetriever(),  # type: ignore[arg-type]
        llm_callable=handler,
    )

    assert result["verified"] is True
    assert result["num_sources"] == 1
    assert result["sources"][0]["source_type"] == "graph_evidence"
    assert result["sources"][0]["entity_ids"] == ["E002"]
    assert result["sources"][0]["relationship_ids"] == ["R002"]
    assert result["provenance"]["doc_ids"] == ["dsid_0b129c86cc6240b088a137d6634eef25"]
    assert result["provenance"]["chunk_ids"] == ["dsid_0b129c86cc6240b088a137d6634eef25_chunk_3"]
    assert result["provenance"]["entity_ids"] == ["E002"]
    assert result["provenance"]["relationship_ids"] == ["R002"]


def test_combined_graph_and_document_evidence_question(
    shared_retrieval_registry: RetrievalRegistry,
) -> None:
    """Verify combined FAISS + BM25 + KG retrieval flows end-to-end with all 4 provenance IDs."""
    seen_prompt: dict[str, str] = {}

    def handler(prompt: str) -> str:
        if "ANSWER TO VERIFY" in prompt:
            seen_prompt["verify"] = prompt
            return (
                "VERIFIED: YES\n"
                "CONFIDENCE: HIGH\n"
                "REASON: Both [Evidence 1] and [Graph Fact 1] confirm the reviewers."
            )
        seen_prompt["rag"] = prompt
        return (
            "### Answer\n"
            "Customer communications are reviewed by Customer Success, "
            "the Product Manager for inference, and Security [Evidence 1] [Graph Fact 1].\n\n"
            "### Confidence\n"
            "High — confirmed across both documents and Knowledge Graph facts."
        )

    result = answer_query(
        "Who reviews customer communications?",
        hybrid_retriever=shared_retrieval_registry.hybrid_retriever,
        llm_callable=handler,
        top_k=5,
    )

    assert result["verified"] is True
    assert "VERIFIED KNOWLEDGE GRAPH FACTS:" in seen_prompt["rag"]
    assert "[Graph Fact 1]" in seen_prompt["rag"]
    assert "[Evidence 1]" in seen_prompt["rag"]
    assert result["provenance"]["doc_ids"]
    assert result["provenance"]["chunk_ids"]
    assert any(eid.startswith("E") for eid in result["provenance"]["entity_ids"])
    assert any(rid.startswith("R") for rid in result["provenance"]["relationship_ids"])
    assert len(result["verified_graph_facts"]) >= 1
    assert len(result["citations"]) >= 1


def test_insufficient_evidence_handling_without_fabrication(
    shared_retrieval_registry: RetrievalRegistry,
) -> None:
    """Verify empty evidence short-circuits without calling LLM and verifier blocks ungrounded drafts."""

    class _EmptyHybridRetriever:
        chunk_lookup = {}

        def search(self, query: str, **kwargs) -> dict[str, Any]:
            return {
                "query": query,
                "topics": [],
                "results": [],
                "vector_results": [],
                "bm25_results": [],
                "graph_entities": [],
                "graph_relationships": [],
                "verified_graph_facts": [],
                "citations": [],
                "diagnostics": {
                    "graph_backend": "networkx_fallback",
                    "faiss_available": True,
                    "bm25_available": True,
                    "reranker_available": False,
                    "reranked_applied": False,
                    "counts": {},
                },
            }

    called = {"count": 0}

    def should_not_be_called(_prompt: str) -> str:
        called["count"] += 1
        return "Fabricated answer [Evidence 1]"

    empty_res = answer_query(
        "What is the secret launch code for Project Mars?",
        hybrid_retriever=_EmptyHybridRetriever(),  # type: ignore[arg-type]
        llm_callable=should_not_be_called,
    )
    assert called["count"] == 0
    assert empty_res["verified"] is False
    assert empty_res["verification_confidence"] == "LOW"
    assert empty_res["answer"] == INSUFFICIENT_EVIDENCE_MESSAGE
    assert empty_res["partial_answer"] is None

    # REVIEW-only topic + real corpus where verifier rejects unsupported claim
    def reject_unsupported(_prompt: str) -> str:
        if "ANSWER TO VERIFY" in _prompt:
            return (
                "VERIFIED: NO\n"
                "CONFIDENCE: LOW\n"
                "REASON: Retrieved sources do not specify E006 pool capacity ownership."
            )
        return "Retrieved evidence does not clearly confirm this [Evidence 1]."

    rejected = answer_query(
        "Who owns pool capacity?",
        hybrid_retriever=shared_retrieval_registry.hybrid_retriever,
        llm_callable=reject_unsupported,
        include_review=False,
    )
    assert rejected["verified"] is False
    assert rejected["answer"] == INSUFFICIENT_EVIDENCE_MESSAGE
    assert "E006" not in rejected["provenance"]["entity_ids"]


def test_unavailable_groq_graceful_fallback_and_secret_safety(
    shared_retrieval_registry: RetrievalRegistry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify missing keys and SDK outages degrade gracefully without exposing GROQ_API_KEY."""
    secret_key = "gsk_super_secret_should_never_leak_anywhere"

    # 1. Missing / unconfigured key degrades gracefully at pre-call check
    unconfigured = GroqLLMProvider(api_key="", model="openai/gpt-oss-20b")
    assert unconfigured.configured is False
    assert unconfigured.available is False

    fallback_res = answer_query(
        "Who owns hosted customer updates?",
        hybrid_retriever=shared_retrieval_registry.hybrid_retriever,
        llm_provider=unconfigured,
    )
    assert fallback_res["verified"] is False
    assert fallback_res["verification_confidence"] == "LOW"
    assert fallback_res["answer"] == GROQ_UNAVAILABLE_FALLBACK_MESSAGE
    assert fallback_res["diagnostics"]["fallback_used"] is True
    assert fallback_res["diagnostics"]["llm_configured"] is False
    assert fallback_res["diagnostics"]["llm_available"] is False
    assert fallback_res["num_sources"] > 0
    assert len(fallback_res["verified_graph_facts"]) > 0

    # 2. Retry on transient RateLimitError then fail safely without exposing key
    sleep_calls: list[float] = []
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    resp_429 = httpx.Response(429, request=req)

    class _RateLimitedGroq:
        def __init__(self) -> None:
            self.attempts = 0
            self.chat = SimpleNamespace(
                completions=SimpleNamespace(create=self._create)
            )

        def _create(self, **_kwargs):
            self.attempts += 1
            raise RateLimitError(
                f"Rate limit hit with bearer {secret_key}",
                response=resp_429,
                body=None,
            )

    limited_client = _RateLimitedGroq()
    provider_429 = GroqLLMProvider(
        api_key=secret_key,
        client=limited_client,
        max_attempts=3,
        sleep_fn=sleep_calls.append,
    )

    with caplog.at_level(logging.WARNING):
        rate_res = answer_query(
            "Who owns hosted customer updates?",
            hybrid_retriever=shared_retrieval_registry.hybrid_retriever,
            llm_provider=provider_429,
        )

    assert limited_client.attempts == 3
    assert sleep_calls == [2, 4]
    assert rate_res["verified"] is False
    assert rate_res["diagnostics"]["fallback_used"] is True
    assert rate_res["answer"] == GROQ_UNAVAILABLE_FALLBACK_MESSAGE
    assert rate_res["num_sources"] > 0
    assert secret_key not in repr(provider_429)
    assert secret_key not in str(provider_429.diagnostics())
    assert secret_key not in str(rate_res)
    assert secret_key not in caplog.text

    # 3. APIConnectionError and AuthenticationError raise sanitized GroqUnavailableError
    class _AuthErrGroq:
        def __init__(self, exc) -> None:
            self._exc = exc
            self.chat = SimpleNamespace(
                completions=SimpleNamespace(create=self._raise)
            )

        def _raise(self, **_kwargs):
            raise self._exc

    resp_401 = httpx.Response(401, request=req)
    auth_provider = GroqLLMProvider(
        api_key=secret_key,
        client=_AuthErrGroq(
            AuthenticationError(
                f"Bad key {secret_key}",
                response=resp_401,
                body=None,
            )
        ),
    )
    with pytest.raises(GroqUnavailableError) as exc_info:
        auth_provider("hello")
    assert exc_info.value.category == "authentication_error"
    assert secret_key not in str(exc_info.value)

    auth_res = answer_query(
        "Who owns hosted customer updates?",
        hybrid_retriever=shared_retrieval_registry.hybrid_retriever,
        llm_provider=auth_provider,
    )
    assert auth_res["verified"] is False
    assert auth_res["diagnostics"]["fallback_used"] is True
    assert "authentication" in auth_res["diagnostics"]["fallback_reason"].lower()
    assert secret_key not in str(auth_res)

    conn_provider = GroqLLMProvider(
        api_key=secret_key,
        client=_AuthErrGroq(APIConnectionError(request=req)),
        max_attempts=1,
    )
    with pytest.raises(GroqUnavailableError):
        conn_provider("hello")


def test_citation_correctness_and_verification_failures() -> None:
    """Verify citation validation rejects unknown/missing citations and verification rejects bad drafts."""
    rag_context = {
        "query": "Who owns hosted customer updates?",
        "sources": [
            {
                "evidence_id": "Evidence 1",
                "doc_id": "doc_1",
                "chunk_id": "doc_1_0",
                "title": "Comms Runbook",
                "source_type": "runbook",
                "content": "Support owns hosted customer updates.",
                "entity_ids": ["E002"],
                "relationship_ids": ["R002"],
            }
        ],
        "graph_facts": [
            {
                "graph_fact_id": "Graph Fact 1",
                "relationship_id": "R002",
                "source_entity_id": "E002",
                "source": "Support",
                "relationship": "OWNS",
                "target": "hosted customer updates",
                "source_doc_id": "doc_1",
                "source_chunk_id": "doc_1_0",
                "evidence": "Support owns hosted customer updates.",
            }
        ],
    }

    # Unknown citations fail locally without calling LLM
    llm_called = {"flag": False}

    def verifier_fn(_prompt: str) -> str:
        llm_called["flag"] = True
        return "VERIFIED: YES\nCONFIDENCE: HIGH\nREASON: Valid."

    ok_ev, _ = _validate_citations("Support owns hosted updates [Evidence 1].", rag_context)
    ok_gf, _ = _validate_citations("Support owns hosted updates [Graph Fact 1].", rag_context)
    assert ok_ev is True
    assert ok_gf is True

    no_cit = verify_answer("Support owns hosted updates.", rag_context, verifier_fn)
    assert no_cit["verified"] is False
    assert "no evidence citations" in no_cit["reason"].lower()
    assert llm_called["flag"] is False

    bad_ev = verify_answer(
        "Support owns hosted updates [Evidence 99].",
        rag_context,
        verifier_fn,
    )
    assert bad_ev["verified"] is False
    assert "Evidence 99" in bad_ev["reason"]
    assert llm_called["flag"] is False

    bad_gf = verify_answer(
        "Support owns hosted updates [Evidence 1] [Graph Fact 42].",
        rag_context,
        verifier_fn,
    )
    assert bad_gf["verified"] is False
    assert "Graph Fact 42" in bad_gf["reason"]
    assert llm_called["flag"] is False

    # Malformed verifier format fails safely
    malformed = verify_answer(
        "Support owns hosted updates [Evidence 1].",
        rag_context,
        lambda _p: "Looks fine probably!",
    )
    assert malformed["verified"] is False
    assert malformed["reason"] == "Invalid verification response format."

    # Rejected draft via answer_query preserves partial_answer for debugging while hiding unverified answer
    class _SingleDocHybridRetriever:
        chunk_lookup = {}

        def search(self, query: str, **kwargs) -> dict[str, Any]:
            return {
                "query": query,
                "topics": [],
                "results": [
                    {
                        "chunk_id": "doc_1_0",
                        "doc_id": "doc_1",
                        "title": "Comms Runbook",
                        "source_type": "runbook",
                        "rank": 1,
                        "final_rank": 1,
                        "score": 0.8,
                        "vector_score": 0.8,
                        "rrf_score": 0.03,
                        "content": "Support owns hosted customer updates.",
                        "retrieval_sources": ["faiss"],
                        "linked_entity_ids": ["E002"],
                        "linked_relationship_ids": ["R002"],
                    }
                ],
                "graph_entities": [],
                "graph_relationships": [],
                "verified_graph_facts": [],
                "citations": [],
                "diagnostics": {"graph_backend": "networkx_fallback", "counts": {}},
            }

    def rejecting_llm(prompt: str) -> str:
        if "ANSWER TO VERIFY" in prompt:
            return (
                "VERIFIED: NO\n"
                "CONFIDENCE: LOW\n"
                "REASON: Draft overstated SLA deadline not present in [Evidence 1]."
            )
        return "Support owns hosted updates with a 5 minute SLA [Evidence 1]."

    rejected_res = answer_query(
        "Who owns hosted customer updates?",
        hybrid_retriever=_SingleDocHybridRetriever(),  # type: ignore[arg-type]
        llm_callable=rejecting_llm,
    )
    assert rejected_res["verified"] is False
    assert rejected_res["answer"] == INSUFFICIENT_EVIDENCE_MESSAGE
    assert "5 minute SLA" in (rejected_res["partial_answer"] or "")

    # Formatting cleanup preserved
    cleaned = clean_answer_formatting("Line one<br>Line two<br/>  \n\n\n\nLine three  ")
    assert cleaned == "Line one\nLine two\n\nLine three"
    assert generate_rag_answer("Prompt", lambda _p: "Answer<br>Done") == "Answer\nDone"


def test_ask_and_query_endpoints_auth_company_isolation_and_schemas(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify POST /ask and POST /query auth, 403 tenant isolation, fallback, and live-mocked RAG."""
    settings = _build_settings(monkeypatch, tmp_path)
    app = create_app(settings=settings)

    with TestClient(app) as client:
        # 1. Unauthenticated access rejected with 401
        assert client.post("/ask", json={"query": "Support"}).status_code == 401
        assert client.post("/query", json={"question": "Support"}).status_code == 401

        health_data = client.get("/health").json()
        assert health_data["phase"].startswith("phase-")
        assert health_data["rag_initialized"] is True
        assert health_data["llm"]["configured"] is False

        # Register Alpha Corp and Beta Corp users
        reg_a = client.post(
            "/auth/register",
            json={
                "name": "Alice",
                "company_name": "Alpha Corp",
                "email": "alice@alpha.test",
                "password": "StrongPass123!",
            },
        )
        assert reg_a.status_code == 201
        company_a_id = reg_a.json()["user"]["company"]["id"]

        reg_b = client.post(
            "/auth/register",
            json={
                "name": "Bob",
                "company_name": "Beta Corp",
                "email": "bob@beta.test",
                "password": "StrongPass123!",
            },
        )
        assert reg_b.status_code == 201
        company_b_id = reg_b.json()["user"]["company"]["id"]

        login_a = client.post(
            "/auth/login",
            json={"email": "alice@alpha.test", "password": "StrongPass123!"},
        )
        assert login_a.status_code == 200

        csrf_token = client.cookies.get("memora_csrf") or ""
        csrf_headers = {"X-CSRF-Token": csrf_token}

        # 2. Cross-company authorization checks return 403 on both /ask and /query
        for endpoint in ("/ask", "/query"):
            assert (
                client.post(
                    f"{endpoint}?company_id={company_b_id}",
                    json={"query": "Who owns hosted customer updates?"},
                    headers=csrf_headers,
                ).status_code
                == 403
            )
            assert (
                client.post(
                    endpoint,
                    headers={"X-Company-ID": str(company_b_id), **csrf_headers},
                    json={"query": "Who owns hosted customer updates?"},
                ).status_code
                == 403
            )
            assert (
                client.post(
                    endpoint,
                    json={
                        "query": "Who owns hosted customer updates?",
                        "company_id": company_b_id,
                    },
                    headers=csrf_headers,
                ).status_code
                == 403
            )

        # 3. Validation checks
        assert client.post("/ask", json={"query": "   "}, headers=csrf_headers).status_code == 422
        assert client.post("/query", json={}, headers=csrf_headers).status_code == 422

        # 4. Graceful fallback on unconfigured Groq via real HTTP endpoints
        ask_fallback = client.post(
            "/ask",
            json={"query": "Who owns hosted customer updates?"},
            headers=csrf_headers,
        )
        assert ask_fallback.status_code == 200
        fb_data = ask_fallback.json()
        assert fb_data["workspace_company_id"] == company_a_id
        assert fb_data["verified"] is False
        assert fb_data["answer"] == GROQ_UNAVAILABLE_FALLBACK_MESSAGE
        assert fb_data["diagnostics"]["fallback_used"] is True
        assert fb_data["num_sources"] > 0
        assert fb_data["provenance"]["doc_ids"]
        assert fb_data["provenance"]["entity_ids"]
        assert fb_data["provenance"]["relationship_ids"]

        # 5. Verified grounded generation on both /ask and /query using mocked Groq client
        def handler(prompt: str, _call_idx: int) -> str:
            if "ANSWER TO VERIFY" in prompt:
                return (
                    "VERIFIED: YES\n"
                    "CONFIDENCE: HIGH\n"
                    "REASON: Supported by [Evidence 1] and [Graph Fact 1]."
                )
            return (
                "### Answer\n"
                "Support owns hosted customer updates and designated teams review "
                "customer communications [Evidence 1] [Graph Fact 1].\n\n"
                "### Confidence\n"
                "High — confirmed by document chunks and Knowledge Graph facts."
            )

        app.state.llm_provider = GroqLLMProvider(
            api_key="gsk_fake_test_key_endpoint",
            client=_FakeGroqClient(handler),
        )

        ask_ok = client.post(
            "/ask",
            json={"query": "Who owns hosted customer updates?"},
            headers=csrf_headers,
        )
        query_ok = client.post(
            "/query",
            json={"question": "Who reviews customer communications?"},
            headers=csrf_headers,
        )

        for resp in (ask_ok, query_ok):
            assert resp.status_code == 200
            body = resp.json()
            assert body["workspace_company_id"] == company_a_id
            assert body["verified"] is True
            assert body["verification_confidence"] == "HIGH"
            assert "[Evidence 1]" in body["answer"]
            assert body["num_sources"] == len(body["sources"])
            assert body["sources"][0]["doc_id"]
            assert body["sources"][0]["chunk_id"]
            assert body["graph_facts"]
            assert body["citations"]
            assert body["provenance"]["doc_ids"]
            assert body["provenance"]["chunk_ids"]
            assert body["provenance"]["entity_ids"]
            assert body["provenance"]["relationship_ids"]
            assert body["diagnostics"]["fallback_used"] is False
            timings = body["diagnostics"].get("timings_ms") or {}
            assert timings["total_ms"] >= 0.0
            assert "faiss_ms" in timings
            assert "bm25_ms" in timings
            assert "graph_ms" in timings
            assert "generation_ms" in timings
            assert "verification_ms" in timings
            assert "gsk_fake_test_key_endpoint" not in str(body)


def test_optimization_guards_non_retryable_413_and_fast_citation_rejection() -> None:
    """Verify non-retryable 413 fails on 1st attempt and bad citations short-circuit before LLM."""
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    resp_413 = httpx.Response(413, request=req)
    sleep_calls: list[float] = []

    class _TooLargeGroq:
        def __init__(self) -> None:
            self.attempts = 0
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **_kwargs):
            self.attempts += 1
            raise APIStatusError(
                "Request too large for model",
                response=resp_413,
                body=None,
            )

    client_413 = _TooLargeGroq()
    provider_413 = GroqLLMProvider(
        api_key="gsk_fake_key_for_413_test",
        client=client_413,
        max_attempts=3,
        sleep_fn=sleep_calls.append,
    )
    with pytest.raises(GroqUnavailableError) as exc_info:
        provider_413.generate("Prompt")
    assert client_413.attempts == 1
    assert sleep_calls == []
    assert exc_info.value.category == "payload_too_large"

    llm_calls = 0

    def _never_called(_prompt: str) -> str:
        nonlocal llm_calls
        llm_calls += 1
        return "VERIFIED: YES\nCONFIDENCE: HIGH\nREASON: Ok"

    bad_ctx = {
        "query": "Who owns hosted updates?",
        "sources": [
            {
                "evidence_id": "Evidence 1",
                "doc_id": "D1",
                "chunk_id": "D1_c1",
                "title": "Runbook",
                "content": "Support owns hosted updates.",
            }
        ],
        "graph_facts": [],
    }
    ver_res = verify_answer("Support owns hosted updates [Evidence 9].", bad_ctx, _never_called)
    assert ver_res["verified"] is False
    assert llm_calls == 0
    assert "Evidence 9" in ver_res["reason"]

    from app.rag.verifier import _extract_citation_sets, _format_evidence

    ev_set, gf_set = _extract_citation_sets("Summary across Evidence 1–3 and Graph Fact 1-2.")
    assert ev_set == {"Evidence 1", "Evidence 2", "Evidence 3"}
    assert gf_set == {"Graph Fact 1", "Graph Fact 2"}

    bad_range = verify_answer("Range Evidence 1–9.", bad_ctx, _never_called)
    assert bad_range["verified"] is False
    assert llm_calls == 0

    multi_ctx = {
        "query": "Backup scope?",
        "sources": [
            {"evidence_id": f"Evidence {i}", "doc_id": f"D{i}", "chunk_id": f"C{i}", "title": f"Doc {i}", "content": f"Fact from source {i}."}
            for i in range(1, 5)
        ],
        "graph_facts": [],
    }
    formatted = _format_evidence(multi_ctx, cited_evidence_ids={"Evidence 1"})
    assert "[Evidence 1]" in formatted
    assert "[Evidence 2]" in formatted
    assert "[Evidence 3]" in formatted
    assert "[Evidence 4]" not in formatted


def test_balanced_prompt_budgets_and_verifier_sync() -> None:
    """Verify prompt rank budgets don't starve Evidence 3-5 and stay <= verifier limits."""
    from app.rag.prompt import _EVIDENCE_CHAR_BUDGETS
    from app.rag.verifier import _CITED_CHAR_BUDGETS, _format_evidence

    for idx in range(1, 6):
        assert _CITED_CHAR_BUDGETS[idx] >= _EVIDENCE_CHAR_BUDGETS[idx]
    assert _EVIDENCE_CHAR_BUDGETS[4] >= 600
    assert _EVIDENCE_CHAR_BUDGETS[5] >= 500

    long_tail = "DETAIL_END_"
    sources = [
        {
            "evidence_id": f"Evidence {i}",
            "doc_id": f"doc_{i}",
            "chunk_id": f"doc_{i}_chunk_0",
            "title": f"Doc {i}",
            "graph_fact_ids": ["Graph Fact 1"] if i == 2 else [],
            "content": ("word " * 95) + long_tail,  # ~506 chars
        }
        for i in range(1, 6)
    ]
    ctx = {
        "query": "How do docs connect?",
        "sources": sources,
        "graph_facts": [
            {
                "graph_fact_id": "Graph Fact 1",
                "relationship_id": "R001",
                "source_entity_id": "E001",
                "source": "CSM",
                "relationship": "OWNS",
                "target": "customer updates",
                "source_doc_id": "doc_2",
                "source_chunk_id": "doc_2_chunk_0",
                "linked_evidence_id": "Evidence 2",
                "evidence": "CSM owns customer updates for Private tier.",
            }
        ],
        "graph_entities": [],
    }
    prompt_text = build_rag_prompt(ctx)
    assert prompt_text.count(long_tail) == 5
    assert "Linked Graph Facts: Graph Fact 1" in prompt_text
    assert "Matches Evidence 2" in prompt_text

    cited_formatted = _format_evidence(ctx, cited_evidence_ids={"Evidence 5"})
    assert "[Evidence 5]" in cited_formatted
    assert long_tail in cited_formatted

    from app.rag.prompt import compact_evidence_snippet

    long_email = (
        "From: customer@example.com Subject: Cascade support request "
        + ("background context " * 55)
        + "Upgrade window support coverage: Sat 1:00-4:00am ET weekend maintenance staffed by SRE."
    )
    windowed = compact_evidence_snippet(
        long_email,
        750,
        query="What weekend maintenance coverage applies for Cascade?",
    )
    assert "Subject: Cascade support request" in windowed
    assert "Sat 1:00-4:00am ET" in windowed
    assert "weekend maintenance" in windowed


def test_groq_rate_limit_retry_after_and_tpd_fast_fail() -> None:
    """Verify RateLimitError respects short Retry-After and fast-fails long/TPD waits."""
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")

    class _SeqGroq:
        def __init__(self, responses: list[Any]) -> None:
            self._responses = list(responses)
            self.attempts = 0
            self.chat = SimpleNamespace(
                completions=SimpleNamespace(create=self._create)
            )

        def _create(self, **_kwargs):
            self.attempts += 1
            item = self._responses[min(self.attempts - 1, len(self._responses) - 1)]
            if isinstance(item, Exception):
                raise item
            return item

    # 1. Long Retry-After > 5s fast-fails immediately with 0 sleep
    sleeps_long: list[float] = []
    resp_long = httpx.Response(429, request=req, headers={"retry-after": "28"})
    long_client = _SeqGroq([RateLimitError("Too many requests", response=resp_long, body=None)])
    long_provider = GroqLLMProvider(
        api_key="gsk_test_dummy_key_value",
        client=long_client,
        max_attempts=3,
        sleep_fn=sleeps_long.append,
    )
    with pytest.raises(GroqUnavailableError) as long_err:
        long_provider("hello")
    assert long_err.value.category == "rate_limit"
    assert long_client.attempts == 1
    assert sleeps_long == []

    # 2. Daily TPD limit message fast-fails immediately with 0 sleep
    sleeps_tpd: list[float] = []
    resp_tpd = httpx.Response(429, request=req)
    tpd_client = _SeqGroq(
        [RateLimitError("Rate limit reached for tokens per day (TPD)", response=resp_tpd, body=None)]
    )
    tpd_provider = GroqLLMProvider(
        api_key="gsk_test_dummy_key_value",
        client=tpd_client,
        max_attempts=3,
        sleep_fn=sleeps_tpd.append,
    )
    with pytest.raises(GroqUnavailableError) as tpd_err:
        tpd_provider("hello")
    assert tpd_err.value.category == "rate_limit"
    assert tpd_client.attempts == 1
    assert sleeps_tpd == []

    # 3. Short Retry-After <= 5s waits bounded Retry-After and succeeds on retry
    sleeps_short: list[float] = []
    resp_short = httpx.Response(429, request=req, headers={"retry-after": "1.25"})
    ok_resp = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="Recovered answer [Evidence 1]"))]
    )
    short_client = _SeqGroq(
        [RateLimitError("Temporary burst", response=resp_short, body=None), ok_resp]
    )
    short_provider = GroqLLMProvider(
        api_key="gsk_test_dummy_key_value",
        client=short_client,
        max_attempts=3,
        sleep_fn=sleeps_short.append,
    )
    assert short_provider("hello") == "Recovered answer [Evidence 1]"
    assert short_client.attempts == 2
    assert sleeps_short == [1.25]
