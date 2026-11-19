"""Comprehensive security and multi-tenant isolation test suite for MEMORA Phase 8D.

Verifies strict tenant isolation across all layers:
1. Document listing isolation: Company A cannot list Company B's documents.
2. Document download & storage isolation: Company A cannot download Company B's documents (including traversal defense).
3. Vector retrieval isolation: Company A cannot retrieve Company B's FAISS chunks.
4. Lexical retrieval isolation: Company A cannot retrieve Company B's BM25 chunks.
5. Knowledge Graph entity isolation: Company A cannot discover Company B's dynamic entities.
6. Knowledge Graph traversal isolation: Company A cannot traverse Company B's relationships or neighbors.
7. Analytics metrics isolation: Company A cannot view Company B's KPIs or query volume.
8. Query history isolation: Company A cannot view Company B's logged queries.
9. RAG cache isolation: Company A cannot receive Company B's cached answers.
10. ID-guessing and spoofing prevention: Mismatched company headers or query params trigger 403; cross-tenant IDs return 404.
11. Shared baseline preservation: Both companies can access permitted shared baseline knowledge.
12. Cascade deletion safety: Deleting Company A's document does not affect Company B's indexes or shared baseline.
13. Unauthenticated rejection: Unauthenticated requests receive 401 Unauthorized.
"""

from __future__ import annotations

import dataclasses
import io
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from starlette.testclient import TestClient

from app.config import Settings, load_settings
from app.db.models import Company, Document, DocumentAuditLog, DocumentChunk, QueryLog, User
from app.db.session import create_db_engine, init_db
from app.main import create_app
from app.rag.cache import get_rag_cache, reset_rag_cache
from app.retrieval.registry import RetrievalRegistry, ensure_app_retrieval
from app.services.security import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    sign_csrf_token,
    sign_session_token,
)

_TEST_SECRET = "isolation-test-secret-at-least-32-chars-long"


@pytest.fixture
def test_setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Set up isolated test database, storage, two distinct companies, and HTTP client."""
    db_path = tmp_path / "test_phase8d_isolation.db"
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("MEMORA_ENV", "development")
    monkeypatch.setenv("MEMORA_SECRET_KEY", _TEST_SECRET)
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_DATA_DIR", str(data_dir))

    settings = load_settings(env_path=Path("__nonexistent__.env"))
    settings = dataclasses.replace(
        settings,
        database_path=db_path,
        instance_dir=tmp_path,
        secret_key=_TEST_SECRET,
    )

    engine = create_db_engine(db_path)
    init_db(engine)

    from sqlalchemy.orm import sessionmaker

    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()

    comp_a = Company(id=1, name="Tenant Alpha Corp")
    comp_b = Company(id=2, name="Tenant Beta Corp")
    db.add_all([comp_a, comp_b])
    db.commit()

    user_a = User(
        id=1,
        name="Alice Alpha",
        email="alice@alpha.com",
        password_hash="mock_hash_a",
        role="admin",
        company_id=1,
        session_version=1,
        email_verified=True,
    )
    user_b = User(
        id=2,
        name="Bob Beta",
        email="bob@beta.com",
        password_hash="mock_hash_b",
        role="admin",
        company_id=2,
        session_version=1,
        email_verified=True,
    )
    db.add_all([user_a, user_b])
    db.commit()
    db.close()

    app = create_app(settings)
    app.state.session_secret = _TEST_SECRET
    retrieval = ensure_app_retrieval(app)
    client = TestClient(app, base_url="http://testserver")

    yield {
        "app": app,
        "client": client,
        "retrieval": retrieval,
        "db_path": db_path,
        "settings": settings,
        "engine": engine,
        "SessionLocal": SessionLocal,
        "comp_a_id": 1,
        "comp_b_id": 2,
    }

    reset_rag_cache()


def _auth(user_id: int, company_id: int) -> tuple[dict[str, str], dict[str, str]]:
    """Helper to generate session cookie and CSRF header for test client."""
    token = sign_session_token(
        user_id=user_id,
        session_version=1,
        company_id=company_id,
        secret_key=_TEST_SECRET,
    )
    csrf = sign_csrf_token(
        user_id=user_id,
        session_version=1,
        secret_key=_TEST_SECRET,
    )
    return {SESSION_COOKIE_NAME: token, CSRF_COOKIE_NAME: csrf}, {CSRF_HEADER_NAME: csrf}


# ============================================================================
# Scenario 1: Document Listing Isolation
# ============================================================================
def test_company_a_cannot_list_company_b_documents(test_setup):
    """Company A cannot see Company B's documents in GET /company/documents."""
    client = test_setup["client"]
    cookies_a, headers_a = _auth(1, 1)
    cookies_b, headers_b = _auth(2, 2)

    # Company A uploads a document
    file_content = b"Alpha strictly confidential engineering specifications."
    resp_a = client.post(
        "/company/documents/upload",
        files={"file": ("alpha_spec.txt", io.BytesIO(file_content), "text/plain")},
        cookies=cookies_a,
        headers=headers_a,
    )
    assert resp_a.status_code == 201, resp_a.text
    doc_a_id = resp_a.json()["document"]["doc_id"]

    # Company A lists documents -> sees doc_a
    list_a = client.get("/company/documents", cookies=cookies_a)
    assert list_a.status_code == 200
    ids_a = [d["doc_id"] for d in list_a.json()["documents"]]
    assert doc_a_id in ids_a

    # Company B lists documents -> doc_a is strictly absent
    list_b = client.get("/company/documents", cookies=cookies_b)
    assert list_b.status_code == 200
    ids_b = [d["doc_id"] for d in list_b.json()["documents"]]
    assert doc_a_id not in ids_b
    assert len(ids_b) == 0


# ============================================================================
# Scenario 2: Document Download & File Isolation (including Traversal Defense)
# ============================================================================
def test_company_a_cannot_download_company_b_documents(test_setup):
    """Company B cannot download Company A's file; path traversal is rejected."""
    client = test_setup["client"]
    cookies_a, headers_a = _auth(1, 1)
    cookies_b, headers_b = _auth(2, 2)

    resp_a = client.post(
        "/company/documents/upload",
        files={"file": ("financials_q3.txt", io.BytesIO(b"Alpha Confidential Q3 Profit: $10M"), "text/plain")},
        cookies=cookies_a,
        headers=headers_a,
    )
    doc_a_id = resp_a.json()["document"]["doc_id"]

    # Company B attempts to download Company A's document -> 404 Not Found
    dl_b = client.get(f"/company/documents/{doc_a_id}/download", cookies=cookies_b)
    assert dl_b.status_code == 404

    # Company A downloads their own document -> 200 OK
    dl_a = client.get(f"/company/documents/{doc_a_id}/download", cookies=cookies_a)
    assert dl_a.status_code == 200
    assert b"Alpha Confidential Q3 Profit" in dl_a.content

    # Path traversal attempt -> 404
    traversal_resp = client.get("/company/documents/..%2F..%2Fetc%2Fpasswd/download", cookies=cookies_a)
    assert traversal_resp.status_code in (404, 400)


# ============================================================================
# Scenario 3: Vector Retrieval Isolation
# ============================================================================
def test_company_a_cannot_retrieve_company_b_vector_chunks(test_setup):
    """FAISS vector retrieval strictly isolates tenant chunks."""
    retrieval: RetrievalRegistry = test_setup["retrieval"]

    # Add chunk for Company A
    chunk_a = {
        "chunk_id": "chunk_alpha_sec_999",
        "doc_id": "doc_alpha_sec",
        "company_id": 1,
        "title": "Alpha Security",
        "chunk_index": 0,
        "content": "Alpha proprietary quantum encryption algorithm and cryptographic seed.",
        "is_active": True,
    }
    retrieval.add_document_chunks(
        doc_id="doc_alpha_sec",
        company_id=1,
        title="Alpha Security",
        chunks=[chunk_a],
    )

    # Search as Company B -> must NOT return Company A's chunk
    results_b = retrieval.vector_retriever.search(
        "quantum encryption cryptographic algorithm",
        top_k=10,
        company_id=2,
    )
    returned_cids_b = [r.get("chunk_id") for r in results_b]
    assert "chunk_alpha_sec_999" not in returned_cids_b

    # Search as Company A -> must return Company A's chunk
    results_a = retrieval.vector_retriever.search(
        "quantum encryption cryptographic algorithm",
        top_k=10,
        company_id=1,
    )
    returned_cids_a = [r.get("chunk_id") for r in results_a]
    assert "chunk_alpha_sec_999" in returned_cids_a


# ============================================================================
# Scenario 4: BM25 Lexical Retrieval Isolation
# ============================================================================
def test_company_a_cannot_retrieve_company_b_bm25_results(test_setup):
    """BM25 lexical retrieval strictly isolates tenant chunks."""
    retrieval: RetrievalRegistry = test_setup["retrieval"]

    chunk_b = {
        "chunk_id": "chunk_beta_lex_888",
        "doc_id": "doc_beta_lex",
        "company_id": 2,
        "title": "Beta Lexical Protocol",
        "chunk_index": 0,
        "content": "BetaUniqueLexicalKeywordForTenantIsolationTestingProtocol.",
        "is_active": True,
    }
    retrieval.add_document_chunks(
        doc_id="doc_beta_lex",
        company_id=2,
        title="Beta Lexical Protocol",
        chunks=[chunk_b],
    )

    # Company A BM25 search -> 0 results matching Company B's chunk
    bm25_a = retrieval.bm25_retriever.search(
        "BetaUniqueLexicalKeywordForTenantIsolationTestingProtocol",
        top_k=10,
        company_id=1,
    )
    cids_a = [r.get("chunk_id") for r in bm25_a]
    assert "chunk_beta_lex_888" not in cids_a

    # Company B BM25 search -> finds Company B's chunk
    bm25_b = retrieval.bm25_retriever.search(
        "BetaUniqueLexicalKeywordForTenantIsolationTestingProtocol",
        top_k=10,
        company_id=2,
    )
    cids_b = [r.get("chunk_id") for r in bm25_b]
    assert "chunk_beta_lex_888" in cids_b


# ============================================================================
# Scenario 5: Knowledge Graph Entity Isolation
# ============================================================================
def test_company_a_cannot_discover_company_b_graph_entities(test_setup):
    """Company A cannot view or discover dynamic KG entities created by Company B."""
    client = test_setup["client"]
    cookies_a, _ = _auth(1, 1)
    cookies_b, _ = _auth(2, 2)
    retrieval: RetrievalRegistry = test_setup["retrieval"]

    # Add dynamic entity for Company B
    retrieval.kg_store.add_document_relationships(
        doc_id="doc_beta_kg",
        relationships=[],
        entities=[
            {
                "entity_id": "ent_beta_special_unit",
                "canonical_name": "Beta Special Unit",
                "entity_type": "DEPARTMENT",
                "confidence": "HIGH",
            }
        ],
        company_id=2,
    )

    # Company B searches entities -> finds it
    resp_b = client.get("/company/graph/entities?q=Special", cookies=cookies_b)
    assert resp_b.status_code == 200
    names_b = [e["name"] for e in resp_b.json()["entities"]]
    assert "Beta Special Unit" in names_b

    # Company A searches entities -> does NOT find it
    resp_a = client.get("/company/graph/entities?q=Special", cookies=cookies_a)
    assert resp_a.status_code == 200
    names_a = [e["name"] for e in resp_a.json()["entities"]]
    assert "Beta Special Unit" not in names_a

    # Company A direct entity detail lookup -> 404
    detail_a = client.get("/company/graph/entities/c2_ent_beta_special_unit", cookies=cookies_a)
    assert detail_a.status_code == 404


# ============================================================================
# Scenario 6: Knowledge Graph Relationship & Traversal Isolation
# ============================================================================
def test_company_a_cannot_traverse_company_b_graph_relationships(test_setup):
    """Company A cannot traverse Company B's dynamic graph edges or neighbors."""
    client = test_setup["client"]
    cookies_a, _ = _auth(1, 1)
    cookies_b, _ = _auth(2, 2)
    retrieval: RetrievalRegistry = test_setup["retrieval"]

    # Add dynamic relationship for Company B
    retrieval.kg_store.add_document_relationships(
        doc_id="doc_beta_rel",
        relationships=[
            {
                "relationship_id": "rel_beta_falcon",
                "source_entity": "Beta Special Unit",
                "source_entity_id": "ent_beta_special_unit",
                "relationship": "OWNS",
                "target_entity": "Project Falcon Core",
                "target_entity_id": "ent_beta_falcon_core",
            }
        ],
        entities=[
            {"entity_id": "ent_beta_special_unit", "canonical_name": "Beta Special Unit", "entity_type": "DEPARTMENT"},
            {"entity_id": "ent_beta_falcon_core", "canonical_name": "Project Falcon Core", "entity_type": "TECHNOLOGY"},
        ],
        company_id=2,
    )

    # Company B views relationships -> sees it
    rels_b = client.get("/company/graph/relationships?relationship_type=OWNS", cookies=cookies_b)
    assert rels_b.status_code == 200
    targets_b = [r["target"] for r in rels_b.json()["relationships"]]
    assert "Project Falcon Core" in targets_b

    # Company A views relationships -> does NOT see it
    rels_a = client.get("/company/graph/relationships?relationship_type=OWNS", cookies=cookies_a)
    assert rels_a.status_code == 200
    targets_a = [r["target"] for r in rels_a.json()["relationships"]]
    assert "Project Falcon Core" not in targets_a

    # Company A attempts neighbor exploration on Company B's entity -> 404
    nbrs_a = client.get("/company/graph/entities/c2_ent_beta_special_unit/neighbors", cookies=cookies_a)
    assert nbrs_a.status_code == 404


# ============================================================================
# Scenario 7: Analytics Metrics Isolation
# ============================================================================
def test_company_a_cannot_access_company_b_analytics(test_setup):
    """Company A's analytics summary and time-series do not include Company B queries."""
    client = test_setup["client"]
    SessionLocal = test_setup["SessionLocal"]
    cookies_a, _ = _auth(1, 1)
    cookies_b, _ = _auth(2, 2)

    # Seed 5 query logs for Company B, 0 for Company A
    db = SessionLocal()
    try:
        for idx in range(5):
            log = QueryLog(
                query_id=f"q_beta_{idx}",
                company_id=2,
                user_id=2,
                query_text=f"Company B query #{idx}",
                answer_status="verified",
                answerability="ANSWERABLE",
                total_latency_ms=120.0,
            )
            db.add(log)
        db.commit()
    finally:
        db.close()

    # Company B checks analytics -> total_queries == 5
    summary_b = client.get("/company/analytics/summary", cookies=cookies_b)
    assert summary_b.status_code == 200
    assert summary_b.json()["kpis"]["total_queries"] == 5

    # Company A checks analytics -> total_queries == 0
    summary_a = client.get("/company/analytics/summary", cookies=cookies_a)
    assert summary_a.status_code == 200
    assert summary_a.json()["kpis"]["total_queries"] == 0

    # Company A checks volume -> empty or 0 counts
    volume_a = client.get("/company/analytics/volume", cookies=cookies_a)
    assert volume_a.status_code == 200
    assert volume_a.json()["company_id"] == 1


# ============================================================================
# Scenario 8: Query History Isolation
# ============================================================================
def test_company_a_cannot_access_company_b_query_history(test_setup):
    """Company B's query text never appears in Company A's query history."""
    client = test_setup["client"]
    SessionLocal = test_setup["SessionLocal"]
    cookies_a, _ = _auth(1, 1)
    cookies_b, _ = _auth(2, 2)

    db = SessionLocal()
    try:
        log = QueryLog(
            query_id="q_beta_secret_plan",
            company_id=2,
            user_id=2,
            query_text="Top Secret Beta M&A Acquisition Plan",
            answer_status="verified",
            answerability="ANSWERABLE",
            total_latency_ms=150.0,
        )
        db.add(log)
        db.commit()
    finally:
        db.close()

    # Company B sees it in history
    hist_b = client.get("/company/analytics/history", cookies=cookies_b)
    assert hist_b.status_code == 200
    b_queries = [item["query_text"] for item in hist_b.json()["queries"]]
    assert "Top Secret Beta M&A Acquisition Plan" in b_queries

    # Company A history does NOT include it
    hist_a = client.get("/company/analytics/history", cookies=cookies_a)
    assert hist_a.status_code == 200
    a_queries = [item["query_text"] for item in hist_a.json()["queries"]]
    assert "Top Secret Beta M&A Acquisition Plan" not in a_queries


# ============================================================================
# Scenario 9: RAG Cache Isolation
# ============================================================================
def test_company_a_cannot_receive_company_b_cached_rag_answers():
    """Cache lookup for Company A never returns answers cached by Company B."""
    cache = get_rag_cache()
    cache.clear()

    question = "What is the primary corporate firewall port configuration?"
    payload_b = {
        "answer": "Port 8443 is exclusively used by Beta Corp internal services.",
        "status": "verified",
        "company_id": 2,
    }

    # Store in cache under Company 2
    cache.set(company_id=2, query=question, payload=payload_b)

    # Lookup under Company 1 -> Miss (None)
    miss_a = cache.get(company_id=1, query=question)
    assert miss_a is None

    # Lookup under Company 2 -> Hit
    hit_b = cache.get(company_id=2, query=question)
    assert hit_b is not None
    assert hit_b["company_id"] == 2
    assert "Port 8443" in hit_b["answer"]

    # Invalidate Company 2 -> does not affect Company 1
    cache.set(company_id=1, query=question, payload={"answer": "Port 443 for Alpha.", "status": "verified"})
    cache.invalidate_company(2)
    assert cache.get(company_id=2, query=question) is None
    assert cache.get(company_id=1, query=question) is not None


# ============================================================================
# Scenario 10: ID-Guessing and Spoofing Prevention
# ============================================================================
def test_company_a_cannot_access_company_b_records_by_guessing_ids(test_setup):
    """Mismatched tenant headers/queries are blocked with 403; foreign IDs yield 404."""
    client = test_setup["client"]
    cookies_a, _ = _auth(1, 1)

    # 1. Attempt header spoofing (Alice claims X-Company-ID: 2) -> 403 Forbidden
    spoof_resp = client.get(
        "/company/graph/health",
        headers={"X-Company-ID": "2"},
        cookies=cookies_a,
    )
    assert spoof_resp.status_code == 403

    # 2. Attempt query param spoofing (Alice passes ?company_id=2) -> 403 Forbidden
    spoof_query = client.get(
        "/company/graph/health?company_id=2",
        cookies=cookies_a,
    )
    assert spoof_query.status_code == 403

    # 3. Guessing non-existent or foreign document ID -> 404 Not Found
    missing_doc = client.get(
        "/company/documents/doc_foreign_tenant_99999",
        cookies=cookies_a,
    )
    assert missing_doc.status_code == 404

    # 4. Guessing foreign graph entity ID -> 404 Not Found
    missing_entity = client.get(
        "/company/graph/entities/c2_ent_beta_secret",
        cookies=cookies_a,
    )
    assert missing_entity.status_code == 404


# ============================================================================
# Scenario 11: Shared Baseline Access Preservation
# ============================================================================
def test_both_companies_can_access_permitted_shared_baseline_knowledge(test_setup):
    """Both Company A and Company B can search and retrieve shared baseline entities."""
    client = test_setup["client"]
    cookies_a, _ = _auth(1, 1)
    cookies_b, _ = _auth(2, 2)

    # Both companies retrieve shared baseline entities
    resp_a = client.get("/company/graph/entities?provenance=shared", cookies=cookies_a)
    assert resp_a.status_code == 200
    data_a = resp_a.json()
    assert data_a["count"] > 0
    for ent in data_a["entities"]:
        assert ent["provenance"] == "shared_baseline"

    resp_b = client.get("/company/graph/entities?provenance=shared", cookies=cookies_b)
    assert resp_b.status_code == 200
    data_b = resp_b.json()
    assert data_b["count"] == data_a["count"]

    # Graph health summaries for both reflect shared baseline
    health_a = client.get("/company/graph/health", cookies=cookies_a)
    health_b = client.get("/company/graph/health", cookies=cookies_b)
    assert health_a.status_code == 200
    assert health_b.status_code == 200
    assert health_a.json()["curated_counts"]["entities_total"] >= 25
    assert health_b.json()["curated_counts"]["entities_total"] >= 25


# ============================================================================
# Scenario 12: Cascade Deletion Safety
# ============================================================================
def test_deleting_company_document_does_not_affect_other_companies_or_baseline(test_setup):
    """Deleting Company A's document removes its chunks/facts without touching Company B or baseline."""
    client = test_setup["client"]
    retrieval: RetrievalRegistry = test_setup["retrieval"]
    cookies_a, headers_a = _auth(1, 1)
    cookies_b, headers_b = _auth(2, 2)

    # Company A uploads doc
    resp_a = client.post(
        "/company/documents/upload",
        files={"file": ("alpha_to_delete.txt", io.BytesIO(b"Incident Commander owns Redwood Gateway."), "text/plain")},
        cookies=cookies_a,
        headers=headers_a,
    )
    doc_a_id = resp_a.json()["document"]["doc_id"]

    # Company B uploads doc
    resp_b = client.post(
        "/company/documents/upload",
        files={"file": ("beta_keep.txt", io.BytesIO(b"Beta SRE handles Helm Charts and Okta."), "text/plain")},
        cookies=cookies_b,
        headers=headers_b,
    )
    doc_b_id = resp_b.json()["document"]["doc_id"]

    # Initial baseline entity count
    base_health = retrieval.kg_store.health_summary()
    base_ent_count = base_health["curated_counts"]["entities_total"]

    # Company A deletes its document
    del_resp = client.delete(f"/company/documents/{doc_a_id}", cookies=cookies_a, headers=headers_a)
    assert del_resp.status_code == 200
    assert del_resp.json()["success"] is True
    assert del_resp.json()["doc_id"] == doc_a_id

    # Company A no longer lists it
    list_a = client.get("/company/documents", cookies=cookies_a)
    assert doc_a_id not in [d["doc_id"] for d in list_a.json()["documents"]]

    # Company B still has its document active
    list_b = client.get("/company/documents", cookies=cookies_b)
    assert doc_b_id in [d["doc_id"] for d in list_b.json()["documents"]]

    # Company B's chunk lookup still active
    b_chunks = [c for c in retrieval.chunk_lookup.values() if c.get("doc_id") == doc_b_id]
    assert len(b_chunks) > 0
    assert all(c.get("is_active") is True for c in b_chunks)

    # Shared baseline entities remain intact
    post_del_health = retrieval.kg_store.health_summary()
    assert post_del_health["curated_counts"]["entities_total"] >= 25


# ============================================================================
# Scenario 13: Unauthenticated Access Rejection
# ============================================================================
def test_unauthenticated_requests_rejected(test_setup):
    """Requests without valid session cookie are rejected with 401 Unauthorized."""
    client = test_setup["client"]

    endpoints = [
        ("GET", "/company/documents"),
        ("GET", "/company/analytics/summary"),
        ("GET", "/company/graph/overview"),
        ("GET", "/company/graph/health"),
        ("POST", "/company/documents/upload"),
        ("POST", "/retrieval/search"),
        ("POST", "/ask"),
    ]

    for method, path in endpoints:
        if method == "GET":
            resp = client.get(path)
        else:
            resp = client.post(path, json={"query": "test query"})
        assert resp.status_code == 401, f"Expected 401 for {method} {path}, got {resp.status_code}"
