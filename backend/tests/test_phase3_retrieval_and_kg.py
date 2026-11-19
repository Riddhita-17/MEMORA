"""Phase 3 tests for Knowledge Graph, FAISS, BM25, Cross-Encoder, Hybrid Retrieval, and API auth."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import faiss
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from app.main import create_app
from app.retrieval.bm25_retriever import BM25Retriever
from app.retrieval.graph_store import KnowledgeGraphStore
from app.retrieval.registry import RetrievalRegistry, dispose_app_retrieval
from app.retrieval.reranker import CrossEncoderReranker
from app.retrieval.vector_retriever import FaissVectorRetriever

_DEV_SECRET = "dev-phase3-secret-key-at-least-32-chars-long"


class _FakeResultRecord(dict):
    """Dictionary-backed record supporting key access like neo4j.Record."""


class _FakeSession:
    """In-memory fake Neo4j session verifying parameterized Cypher execution."""

    def __init__(self, driver: "_FakeNeo4jDriver") -> None:
        self._driver = driver

    def __enter__(self) -> "_FakeSession":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False

    def run(self, query: str, **params: Any):
        self._driver.recorded_queries.append((query.strip(), dict(params)))
        q_upper = " ".join(query.split()).upper()

        if "CREATE CONSTRAINT" in q_upper:
            return []

        if "MERGE (E:ENTITY" in q_upper:
            eid = str(params["entity_id"])
            self._driver.entities[eid] = dict(params)
            return []

        if "MERGE (TARGET:CONCEPT" in q_upper:
            rel_type = query.split("-[r:")[1].split(" ")[0].strip()
            self._driver.relationships.append(
                {
                    "source_entity_id": str(params["source_entity_id"]),
                    "target": str(params["target"]),
                    "target_type": str(params["target_type"]),
                    "relationship": rel_type,
                    "relationship_properties": {
                        "relationship_id": str(params["relationship_id"]),
                        "validation_status": str(params["validation_status"]),
                        "validation_reason": str(params["validation_reason"]),
                        "source_status": str(params["source_status"]),
                        "original_source": str(params["original_source"]),
                        "original_target": str(params["original_target"]),
                        "source_document": str(params["source_document"]),
                        "source_doc_id": str(params["source_doc_id"]),
                        "source_chunk_id": str(params["source_chunk_id"]),
                        "evidence": str(params["evidence"]),
                        "confidence": str(params["confidence"]),
                        "extraction_method": str(params["extraction_method"]),
                    },
                }
            )
            return []

        if "MATCH (E:ENTITY) RETURN COUNT(E)" in q_upper:
            return _SingleResult({"c": len(self._driver.entities)})

        if "MATCH ()-[R]->() RETURN COUNT(R)" in q_upper:
            return _SingleResult({"c": len(self._driver.relationships)})

        if "MATCH (E:ENTITY)" in q_upper:
            if self._driver.fail_on_query:
                raise RuntimeError("Simulated mid-query Neo4j failure")
            return [_FakeResultRecord(e) for e in self._driver.entities.values()]

        if "MATCH (S)-[R]->(T)" in q_upper:
            if self._driver.fail_on_query:
                raise RuntimeError("Simulated mid-query Neo4j failure")
            records: list[_FakeResultRecord] = []
            for rel in self._driver.relationships:
                src = self._driver.entities.get(rel["source_entity_id"], {})
                records.append(
                    _FakeResultRecord(
                        {
                            "source_entity_id": rel["source_entity_id"],
                            "source": src.get("canonical_name", "Unknown"),
                            "source_surface_form": src.get("surface_form", ""),
                            "source_type": src.get("entity_type", "UNKNOWN"),
                            "relationship": rel["relationship"],
                            "target_entity_id": "",
                            "target": rel["target"],
                            "target_type": rel["target_type"],
                            "relationship_properties": rel["relationship_properties"],
                        }
                    )
                )
            return records

        return []


class _SingleResult(list):
    def __init__(self, row: dict[str, Any]) -> None:
        super().__init__([_FakeResultRecord(row)])

    def single(self) -> _FakeResultRecord:
        return self[0]


class _FakeNeo4jDriver:
    """Simulated Neo4j driver for testing sync, Cypher reads, and failover."""

    def __init__(self, *, available: bool = True) -> None:
        self.available = available
        self.fail_on_query = False
        self.closed = False
        self.entities: dict[str, dict[str, Any]] = {}
        self.relationships: list[dict[str, Any]] = []
        self.recorded_queries: list[tuple[str, dict[str, Any]]] = []

    def verify_connectivity(self) -> None:
        if not self.available:
            raise ConnectionError("Simulated Neo4j offline")

    def session(self, database: str = "neo4j") -> _FakeSession:
        return _FakeSession(self)

    def close(self) -> None:
        self.closed = True


def _build_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    db_path = tmp_path / "phase3_accounts.db"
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


def test_curated_csv_counts_ids_and_validation_splits() -> None:
    """Verify curated CSV assets preserve 27 entities (25/2) and 35 relationships (33/2)."""
    settings = load_settings(env_path=Path("__nonexistent__.env"))
    store = KnowledgeGraphStore.from_config(
        entities_csv=settings.graph_entities_csv,
        relationships_csv=settings.graph_relationships_csv,
        neo4j_configured=False,
    )
    summary = store.health_summary()
    counts = summary["curated_counts"]

    assert summary["csv_load_error"] is None
    assert summary["quarantined_count"] == 0
    assert counts["entities_total"] == 27
    assert counts["entities_accept"] == 25
    assert counts["entities_review"] == 2
    assert counts["relationships_total"] == 35
    assert counts["relationships_accept"] == 33
    assert counts["relationships_review"] == 2

    accept_entities, backend = store.list_entities(include_review=False, limit=100)
    all_entities, _ = store.list_entities(include_review=True, limit=100)
    assert backend == "networkx_fallback"
    assert len(accept_entities) == 25
    assert len(all_entities) == 27

    review_ids = {
        e["entity_id"] for e in all_entities if e["validation_status"] == "REVIEW"
    }
    assert review_ids == {"E006", "E018"}

    accept_rels, _ = store.search_relationships(include_review=False, top_k=100)
    all_rels, _ = store.search_relationships(include_review=True, top_k=100)
    assert len(accept_rels) == 33
    assert len(all_rels) == 35
    assert {r["relationship_id"] for r in all_rels} == {
        f"R{i:03d}" for i in range(1, 36)
    }
    assert all(r["source_doc_id"] and r["source_chunk_id"] and r["evidence"] for r in all_rels)


def test_malformed_graph_rows_are_quarantined_not_silently_discarded(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Malformed, duplicate, or unsupported CSV rows must be logged and quarantined explicitly."""
    ent_csv = tmp_path / "entities.csv"
    rel_csv = tmp_path / "relationships.csv"

    pd.DataFrame(
        [
            {
                "entity_id": "E001",
                "canonical_name": "Support",
                "surface_form": "Support",
                "entity_type": "DEPARTMENT",
                "validation_status": "ACCEPT",
            },
            {
                "entity_id": "E001",
                "canonical_name": "Support Duplicate",
                "surface_form": "Support",
                "entity_type": "DEPARTMENT",
                "validation_status": "ACCEPT",
            },
            {
                "entity_id": "E002",
                "canonical_name": "",
                "surface_form": "",
                "entity_type": "ROLE",
                "validation_status": "ACCEPT",
            },
        ]
    ).to_csv(ent_csv, index=False)

    pd.DataFrame(
        [
            {
                "source_entity_id": "E001",
                "source_entity": "Support",
                "relationship": "OWNS",
                "target_entity": "hosted customer updates",
                "target_type": "CONCEPT",
                "validation_status": "ACCEPT",
                "source_doc_id": "doc_1",
                "source_chunk_id": "doc_1_0",
                "evidence": "Support owns hosted customer updates.",
            },
            {
                "source_entity_id": "E001",
                "source_entity": "Support",
                "relationship": "INVALID_EDGE_TYPE",
                "target_entity": "something",
                "target_type": "CONCEPT",
                "validation_status": "ACCEPT",
                "source_doc_id": "doc_1",
                "source_chunk_id": "doc_1_0",
                "evidence": "Invalid relationship type.",
            },
            {
                "source_entity_id": "E999",
                "source_entity": "Ghost Team",
                "relationship": "OWNS",
                "target_entity": "nothing",
                "target_type": "CONCEPT",
                "validation_status": "ACCEPT",
                "source_doc_id": "doc_1",
                "source_chunk_id": "doc_1_0",
                "evidence": "Unknown source_entity_id.",
            },
        ]
    ).to_csv(rel_csv, index=False)

    with caplog.at_level(logging.WARNING):
        store = KnowledgeGraphStore.from_config(
            entities_csv=ent_csv,
            relationships_csv=rel_csv,
            neo4j_configured=False,
        )

    summary = store.health_summary()
    assert summary["curated_counts"]["entities_total"] == 1
    assert summary["curated_counts"]["relationships_total"] == 1
    assert summary["quarantined_count"] == 4
    reasons = {rec["reason"] for rec in summary["quarantined_records"]}
    assert "duplicate_entity_id" in reasons
    assert "missing_required_entity_id_or_canonical_name" in reasons
    assert "unsupported_relationship_type:INVALID_EDGE_TYPE" in reasons
    assert "unknown_source_entity_id:E999" in reasons
    assert "Quarantined" in caplog.text


def test_neo4j_available_parameterized_cypher_and_failover() -> None:
    """Verify Neo4j sync/read when online, empty-DB fallback, and mid-query failover."""
    settings = load_settings(env_path=Path("__nonexistent__.env"))
    driver = _FakeNeo4jDriver(available=True)

    store = KnowledgeGraphStore.from_config(
        entities_csv=settings.graph_entities_csv,
        relationships_csv=settings.graph_relationships_csv,
        neo4j_configured=True,
        neo4j_driver=driver,
    )

    # Connected to empty Neo4j -> falls back gracefully until seeded
    assert store.neo4j_available is True
    assert store.neo4j_seeded is False
    assert store.active_backend == "networkx_fallback"

    imported = store.sync_to_neo4j(include_review=False)
    assert imported == {"entities_imported": 25, "relationships_imported": 33}
    assert store.neo4j_seeded is True
    assert store.active_backend == "neo4j"

    # Parameterized Cypher checks: no hardcoded user strings in Cypher template
    merge_queries = [q for q, _ in driver.recorded_queries if "MERGE (E:ENTITY" in q.upper()]
    assert len(merge_queries) == 25
    assert all("$entity_id" in q for q in merge_queries)

    entities, ent_backend = store.list_entities(query="Support", include_review=False)
    rels, rel_backend = store.search_relationships(
        query="hosted customer updates",
        include_review=False,
    )
    assert ent_backend == "neo4j"
    assert rel_backend == "neo4j"
    assert any(e["canonical_name"] == "Support" for e in entities)
    assert any(r["relationship"] == "OWNS" and r["relationship_id"] for r in rels)

    # Simulate Neo4j crashing mid-request -> automatic NetworkX fallback without exception
    driver.fail_on_query = True
    fallback_rels, after_backend = store.search_relationships(query="rollback", include_review=False)
    assert after_backend == "networkx_fallback"
    assert store.active_backend == "networkx_fallback"
    assert any(r["source"] == "Incident Commander" for r in fallback_rels)

    store.close()
    assert driver.closed is True


def test_neo4j_unavailable_real_driver_fallback_hides_password() -> None:
    """Verify real Neo4j driver failure on unreachable port falls back without leaking secrets."""
    settings = load_settings(env_path=Path("__nonexistent__.env"))
    secret_pw = "super-secret-neo4j-password-do-not-expose"
    store = KnowledgeGraphStore.from_config(
        entities_csv=settings.graph_entities_csv,
        relationships_csv=settings.graph_relationships_csv,
        neo4j_uri="neo4j://127.0.0.1:17999",
        neo4j_user="neo4j",
        neo4j_password=secret_pw,
        neo4j_configured=True,
        connect_timeout=0.3,
    )
    try:
        summary = store.health_summary()
        assert summary["neo4j_configured"] is True
        assert summary["neo4j_available"] is False
        assert summary["active_backend"] == "networkx_fallback"
        assert summary["curated_counts"]["entities_total"] == 27
        assert secret_pw not in str(summary)

        rels, backend = store.search_relationships(query="hosted customer updates")
        assert backend == "networkx_fallback"
        assert len(rels) >= 1
    finally:
        store.close()


def test_faiss_non_identity_mapping_and_missing_fallback(tmp_path: Path) -> None:
    """Verify FAISS uses MEMORA_faiss_mapping.csv offsets and handles missing assets."""
    chunks_df = pd.DataFrame(
        [
            {
                "chunk_id": "doc_a_0",
                "doc_id": "doc_a",
                "source_type": "runbook",
                "title": "Alpha Doc",
                "chunk_index": 0,
                "content": "Alpha document content",
                "word_count": 3,
            },
            {
                "chunk_id": "doc_b_0",
                "doc_id": "doc_b",
                "source_type": "policy",
                "title": "Beta Doc",
                "chunk_index": 0,
                "content": "Beta document content",
                "word_count": 3,
            },
        ]
    )

    index = faiss.IndexFlatIP(4)
    vectors = np.array(
        [
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
        ],
        dtype="float32",
    )
    index.add(vectors)
    index_path = tmp_path / "test.index"
    faiss.write_index(index, str(index_path))

    # Intentionally swapped mapping: faiss_index 0 -> dataframe row 1 (Beta Doc)
    mapping_path = tmp_path / "mapping.csv"
    pd.DataFrame(
        [
            {"faiss_index": 0, "chunk_dataframe_index": 1},
            {"faiss_index": 1, "chunk_dataframe_index": 0},
        ]
    ).to_csv(mapping_path, index=False)

    class _FakeEncoder:
        def get_embedding_dimension(self) -> int:
            return 4

        def encode(self, texts, convert_to_numpy=True, normalize_embeddings=True):
            return np.array([[1.0, 0.0, 0.0, 0.0]], dtype="float32")

    retriever = FaissVectorRetriever.from_paths(
        index_path=index_path,
        mapping_path=mapping_path,
        chunks_df=chunks_df,
        model_name="fake-4d",
        embedding_model=_FakeEncoder(),
    )
    assert retriever.available is True
    hits = retriever.search("find first vector", top_k=1)
    assert len(hits) == 1
    assert hits[0]["faiss_index"] == 0
    assert hits[0]["chunk_id"] == "doc_b_0"
    assert hits[0]["doc_id"] == "doc_b"

    # Missing index file degrades gracefully
    missing = FaissVectorRetriever.from_paths(
        index_path=tmp_path / "does_not_exist.index",
        mapping_path=mapping_path,
        chunks_df=chunks_df,
        model_name="fake-4d",
        embedding_model=_FakeEncoder(),
    )
    assert missing.available is False
    assert missing.search("find anything") == []
    assert missing.diagnostics()["fallback_reason"] is not None


def test_bm25_keyword_retrieval_and_empty_corpus() -> None:
    """Verify BM25Okapi lexical scoring returns relevant documents and degrades on empty corpus."""
    settings = load_settings(env_path=Path("__nonexistent__.env"))
    chunks_df = pd.read_parquet(settings.chunks_path)
    bm25 = BM25Retriever(chunks_df)

    assert bm25.available is True
    assert bm25.diagnostics()["num_chunks"] == 1785

    hits = bm25.search("Incident Commander rollback", top_k=5)
    assert len(hits) > 0
    assert hits[0]["bm25_score"] > 0
    assert hits[0]["retrieval_method"] == "bm25"
    assert hits[0]["doc_id"] and hits[0]["chunk_id"]

    empty_bm25 = BM25Retriever(pd.DataFrame())
    assert empty_bm25.available is False
    assert empty_bm25.search("rollback") == []


def test_cross_encoder_reranker_active_and_fallback() -> None:
    """Verify Cross-Encoder active reordering and graceful fallback when offline or failing."""
    candidates = [
        {"chunk_id": "c1", "doc_id": "d1", "content": "First low relevance", "rrf_score": 0.9},
        {"chunk_id": "c2", "doc_id": "d2", "content": "Second high relevance", "rrf_score": 0.4},
    ]

    class _MockScorer:
        def predict(self, pairs):
            return [0.15, 0.95]

    active = CrossEncoderReranker.from_config(
        model_name="mock-cross-encoder",
        model=_MockScorer(),
    )
    assert active.available is True
    reranked, applied = active.rerank("query", candidates, top_k=2, enabled=True)
    assert applied is True
    assert [item["chunk_id"] for item in reranked] == ["c2", "c1"]
    assert reranked[0]["final_rank"] == 1
    assert reranked[0]["reranked"] is True
    assert reranked[0]["rerank_score"] == pytest.approx(0.95)

    # Disabled / unavailable model preserves RRF order cleanly
    unavailable = CrossEncoderReranker(model=None, model_name="missing", init_error="not cached")
    assert unavailable.available is False
    preserved, applied_missing = unavailable.rerank("query", candidates, top_k=2, enabled=True)
    assert applied_missing is False
    assert [item["chunk_id"] for item in preserved] == ["c1", "c2"]
    assert all(item["rerank_score"] is None and item["reranked"] is False for item in preserved)

    class _FailingScorer:
        def predict(self, pairs):
            raise RuntimeError("Inference failed")

    failing = CrossEncoderReranker(model=_FailingScorer(), model_name="failing")
    preserved_err, applied_err = failing.rerank("query", candidates, top_k=2, enabled=True)
    assert applied_err is False
    assert [item["chunk_id"] for item in preserved_err] == ["c1", "c2"]


def test_end_to_end_hybrid_kg_regression_and_api_auth(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify full FastAPI lifespan, regression queries, provenance citations, auth, and 403 isolation."""
    settings = _build_settings(monkeypatch, tmp_path)
    app = create_app(settings=settings)

    # Unauthenticated calls must fail with 401 across all /graph/* and /retrieval/* endpoints
    with TestClient(app) as client:
        for method, path, kwargs in [
            ("GET", "/graph/health", {}),
            ("GET", "/graph/entities", {}),
            ("GET", "/graph/relationships", {}),
            ("POST", "/graph/search", {"json": {"query": "Support"}}),
            ("GET", "/retrieval/health", {}),
            ("GET", "/retrieval/diagnostics", {}),
            ("POST", "/retrieval/search", {"json": {"query": "Support"}}),
        ]:
            resp = client.request(method, path, **kwargs)
            assert resp.status_code == 401, f"Expected 401 on {method} {path}, got {resp.status_code}"

        # /health reports live non-secret retrieval readiness
        health_resp = client.get("/health")
        assert health_resp.status_code == 200
        health_data = health_resp.json()
        assert health_data["phase"].startswith("phase-")
        assert health_data["retrieval_initialized"] is True
        assert health_data["retrieval"]["corpus"]["chunks_loaded"] == 1785
        assert health_data["retrieval"]["faiss"]["ntotal"] == 1785
        assert health_data["retrieval"]["faiss"]["dimension"] == 384

        # Singleton stays reused across requests within lifespan
        reg_before = app.state.retrieval
        assert isinstance(reg_before, RetrievalRegistry)

        # Register two separate companies cleanly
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

        # Log back in as Alice so cookie session belongs to Alpha Corp
        login_a = client.post(
            "/auth/login",
            json={"email": "alice@alpha.test", "password": "StrongPass123!"},
        )
        assert login_a.status_code == 200

        csrf_token = client.cookies.get("memora_csrf") or ""
        csrf_headers = {"X-CSRF-Token": csrf_token}

        # Tenant isolation: targeting Beta Corp via query, header, or body fails with 403
        assert client.get(f"/graph/health?company_id={company_b_id}").status_code == 403
        assert (
            client.get(
                "/retrieval/health",
                headers={"X-Company-ID": str(company_b_id)},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/retrieval/search",
                json={"query": "Support", "company_id": company_b_id},
                headers=csrf_headers,
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/graph/search",
                json={"query": "Support", "company_id": str(company_b_id)},
                headers=csrf_headers,
            ).status_code
            == 403
        )

        # Authenticated graph health & list endpoints
        g_health = client.get("/graph/health")
        assert g_health.status_code == 200
        g_data = g_health.json()
        assert g_data["workspace_company_id"] == company_a_id
        assert g_data["active_backend"] == "networkx_fallback"
        assert g_data["curated_counts"]["entities_total"] == 27
        assert g_data["curated_counts"]["relationships_total"] == 35

        assert client.get("/graph/entities").json()["count"] == 25
        assert client.get("/graph/entities?include_review=true").json()["count"] == 27
        assert client.get("/graph/relationships").json()["count"] == 33
        assert client.get("/graph/relationships?include_review=true").json()["count"] == 35

        g_search = client.post(
            "/graph/search",
            json={"query": "hosted customer updates"},
            headers=csrf_headers,
        )
        assert g_search.status_code == 200
        gs_data = g_search.json()
        assert gs_data["relationship_count"] >= 1
        assert gs_data["relationships"][0]["source"] == "Support"

        # Authenticated retrieval diagnostics
        r_diag = client.get("/retrieval/diagnostics")
        assert r_diag.status_code == 200
        rd_data = r_diag.json()
        assert rd_data["workspace_company_id"] == company_a_id
        assert rd_data["retrieval"]["faiss"]["available"] is True
        assert rd_data["retrieval"]["faiss"]["ntotal"] == 1785
        assert rd_data["retrieval"]["bm25"]["available"] is True

        # Empty/whitespace query returns 422
        assert (
            client.post(
                "/retrieval/search",
                json={"query": "   "},
                headers=csrf_headers,
            ).status_code
            == 422
        )

        # Riddhita regression queries + citations/provenance validation
        regression_expectations = [
            ("Who owns hosted customer updates?", "Support"),
            ("Who owns private customer updates?", "CSM"),
            ("Who is responsible for rollback decisions?", "Incident Commander"),
            ("Who owns ingress and load balancing?", "Solution Engineer"),
        ]
        for query_text, expected_source in regression_expectations:
            search_resp = client.post(
                "/retrieval/search",
                json={"query": query_text, "top_k": 5},
                headers=csrf_headers,
            )
            assert search_resp.status_code == 200
            payload = search_resp.json()
            assert payload["workspace_company_id"] == company_a_id
            assert len(payload["vector_results"]) > 0
            assert len(payload["bm25_results"]) > 0
            assert len(payload["results"]) > 0
            assert len(payload["citations"]) > 0
            sources = {r["source"] for r in payload["graph_relationships"]}
            assert expected_source in sources, f"Expected {expected_source} for {query_text}, got {sources}"
            assert all(c["doc_id"] for c in payload["citations"])

        reviews_resp = client.post(
            "/retrieval/search",
            json={"query": "Who reviews customer communications?", "top_k": 5},
            headers=csrf_headers,
        ).json()
        assert any(r["relationship"] == "REVIEWS" for r in reviews_resp["graph_relationships"])

        # REVIEW-only concept "pool capacity" (E006) must be excluded by default (abstention preserved)
        abstention_resp = client.post(
            "/retrieval/search",
            json={"query": "Who owns pool capacity?", "include_review": False},
            headers=csrf_headers,
        ).json()
        assert not any(
            rel.get("source_entity_id") == "E006"
            for rel in abstention_resp["verified_graph_facts"]
        )

        # Singleton instance did not recreate on per-request basis
        assert app.state.retrieval is reg_before

    # After TestClient exit, lifespan cleanup disposed retrieval state
    assert getattr(app.state, "retrieval", None) is None
    dispose_app_retrieval(app)
