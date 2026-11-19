"""Automated tests for MEMORA Phase 8B: Enterprise Analytics Dashboard.

Verifies:
- Query history persistence on RAG calls
- Summary KPI calculations and rate math
- Daily query volume time series generation
- Answer quality and answerability distribution
- Latency percentiles (avg, median, p95) and empty-set safety
- Unanswered query clustering and missing aspect analysis
- Most accessed knowledge sources aggregation
- Paginated query history with search and status filters
- Strict tenant isolation between companies
- Unauthorized access rejection
"""

from __future__ import annotations

import dataclasses
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text
from starlette.testclient import TestClient

from app.config import load_settings
from app.db.models import Company, Document, DocumentChunk, QueryLog, User
from app.db.session import create_db_engine, init_db
from app.main import create_app
from app.services.analytics_service import (
    compute_percentiles,
    get_analytics_summary,
    get_answer_quality_distribution,
    get_latency_metrics,
    get_query_history,
    get_query_volume_time_series,
    get_top_sources,
    get_unanswered_analysis,
    parse_date_range,
    record_query_log,
)
from app.services.security import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    sign_csrf_token,
    sign_session_token,
)

_TEST_SECRET = "test-secret-key-at-least-32-chars-long-for-testing"


@pytest.fixture
def analytics_test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Set up isolated SQLite database, test companies, test users, and client."""
    db_path = tmp_path / "test_analytics.db"
    monkeypatch.setenv("MEMORA_ENV", "development")
    monkeypatch.setenv("MEMORA_SECRET_KEY", _TEST_SECRET)
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_DATA_DIR", str(tmp_path / "data"))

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
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    db = SessionLocal()

    # Seed 2 distinct companies
    comp1 = Company(id=1, name="Acme Logistics")
    comp2 = Company(id=2, name="Nexus Cyber")
    db.add_all([comp1, comp2])
    db.commit()

    user1 = User(
        id=1,
        name="Alice Acme",
        email="alice@acme.com",
        password_hash="mock_hash",
        role="admin",
        company_id=1,
        session_version=1,
        email_verified=True,
    )
    user2 = User(
        id=2,
        name="Bob Acme",
        email="bob@acme.com",
        password_hash="mock_hash",
        role="member",
        company_id=1,
        session_version=1,
        email_verified=True,
    )
    user3 = User(
        id=3,
        name="Charlie Nexus",
        email="charlie@nexus.com",
        password_hash="mock_hash",
        role="admin",
        company_id=2,
        session_version=1,
        email_verified=True,
    )
    db.add_all([user1, user2, user3])
    db.commit()

    # Seed an indexed document for company 1
    doc1 = Document(
        doc_id="doc_acme_1",
        company_id=1,
        uploaded_by_user_id=1,
        filename="acme_manual.pdf",
        title="Acme Operations Manual",
        content_type="application/pdf",
        file_size=10240,
        sha256_hash="hash_acme_1",
        version=1,
        status="indexed",
        chunk_count=3,
    )
    db.add(doc1)
    db.commit()

    db.close()

    app = create_app(settings)
    app.state.session_secret = _TEST_SECRET
    client = TestClient(app, base_url="http://testserver")

    yield {
        "app": app,
        "client": client,
        "db_path": db_path,
        "settings": settings,
        "engine": engine,
        "SessionLocal": SessionLocal,
    }


def _auth_headers(user_id: int, company_id: int) -> tuple[dict[str, str], dict[str, str]]:
    session_tok = sign_session_token(
        user_id=user_id,
        session_version=1,
        company_id=company_id,
        secret_key=_TEST_SECRET,
    )
    csrf_tok = sign_csrf_token(
        user_id=user_id,
        session_version=1,
        secret_key=_TEST_SECRET,
    )
    cookies = {
        SESSION_COOKIE_NAME: session_tok,
        CSRF_COOKIE_NAME: csrf_tok,
    }
    headers = {
        CSRF_HEADER_NAME: csrf_tok,
        "Origin": "http://testserver",
    }
    return cookies, headers


def test_percentile_calculations() -> None:
    """Verify compute_percentiles accurately calculates avg, median, p90, p95 on known distributions."""
    # Empty set safety
    empty = compute_percentiles([])
    assert empty["avg"] == 0.0
    assert empty["median"] == 0.0
    assert empty["p95"] == 0.0
    assert empty["count"] == 0

    # Single value
    single = compute_percentiles([100.0])
    assert single["avg"] == 100.0
    assert single["median"] == 100.0
    assert single["min"] == 100.0
    assert single["max"] == 100.0

    # 10 values from 10 to 100
    vals = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0]
    res = compute_percentiles(vals)
    assert res["count"] == 10
    assert res["avg"] == 55.0
    assert res["median"] == 55.0
    assert res["min"] == 10.0
    assert res["max"] == 100.0
    assert res["p95"] >= 90.0


def test_record_query_log_status_derivations(analytics_test_env) -> None:
    """Verify record_query_log correctly maps answer statuses, latencies, and sanitized metadata."""
    SessionLocal = analytics_test_env["SessionLocal"]

    # 1. Verified high-confidence answer
    qid1 = record_query_log(
        session_factory=SessionLocal,
        company_id=1,
        user_id=1,
        query_text="What is the maintenance window protocol?",
        result_data={
            "verified": True,
            "verification_confidence": "HIGH",
            "answerability": "ANSWERABLE",
            "sufficient_evidence": True,
            "sources": [{"chunk_id": "c1", "title": "Maintenance Guide", "score": 0.85}],
            "graph_facts": ["MaintenanceWindow OWNS Protocol"],
            "diagnostics": {
                "timings_ms": {"total_ms": 1250.0, "retrieval_ms": 80.0, "verification_ms": 250.0}
            },
        },
    )
    assert qid1 is not None and qid1.startswith("qry_")

    # 2. Partially verified answer
    qid2 = record_query_log(
        session_factory=SessionLocal,
        company_id=1,
        user_id=2,
        query_text="What are the disaster recovery targets?",
        result_data={
            "verified": True,
            "verification_confidence": "MEDIUM",
            "answerability": "PARTIALLY_ANSWERABLE",
            "sufficient_evidence": True,
            "sources": [{"chunk_id": "c2", "title": "DR Policy"}],
            "diagnostics": {"timings_ms": {"total_ms": 2100.0, "retrieval_ms": 70.0}},
        },
    )

    # 3. Insufficient evidence / unanswered question
    qid3 = record_query_log(
        session_factory=SessionLocal,
        company_id=1,
        user_id=1,
        query_text="Who approved the internal cloud budget?",
        result_data={
            "verified": False,
            "verification_confidence": "NONE",
            "answerability": "NOT_ANSWERABLE",
            "sufficient_evidence": False,
            "missing_aspects": ["Budget Approval Authority", "Internal Cloud Cost"],
            "sources": [],
            "diagnostics": {"timings_ms": {"total_ms": 65.0, "retrieval_ms": 65.0}},
        },
    )

    # 4. Rate-limited request
    qid4 = record_query_log(
        session_factory=SessionLocal,
        company_id=1,
        user_id=2,
        query_text="Explain GDPR retention requirements in full detail.",
        result_data={
            "verified": False,
            "verification_confidence": "LOW",
            "answerability": "ANSWERABLE",
            "sufficient_evidence": True,
            "diagnostics": {
                "rate_limited": True,
                "timings_ms": {"total_ms": 400.0, "retrieval_ms": 75.0},
            },
        },
    )

    # Inspect stored records
    db = SessionLocal()
    logs = db.query(QueryLog).filter(QueryLog.company_id == 1).order_by(QueryLog.id).all()
    assert len(logs) == 4

    assert logs[0].answer_status == "verified"
    assert logs[0].verification_confidence == "HIGH"
    assert logs[0].total_latency_ms == 1250.0
    assert logs[0].num_sources == 1

    assert logs[1].answer_status == "partially_verified"
    assert logs[1].answerability == "PARTIALLY_ANSWERABLE"

    assert logs[2].answer_status == "insufficient_evidence"
    assert logs[2].answerability == "NOT_ANSWERABLE"
    assert "Budget Approval Authority" in logs[2].missing_aspects_json

    assert logs[3].answer_status == "rate_limited"

    db.close()


def test_analytics_summary_and_aggregations(analytics_test_env) -> None:
    """Verify get_analytics_summary computes accurate verification rates, user counts, and KPIs."""
    SessionLocal = analytics_test_env["SessionLocal"]
    db = SessionLocal()

    # Seed 5 queries for Company 1 across User 1 and User 2
    for i in range(3):
        db.add(
            QueryLog(
                query_id=f"qry_test_v_{i}",
                company_id=1,
                user_id=1 if i == 0 else 2,
                query_text=f"Question {i}",
                answer_status="verified",
                answerability="ANSWERABLE",
                verification_confidence="HIGH",
                total_latency_ms=1000.0 + (i * 100),
                retrieval_latency_ms=50.0,
                verification_latency_ms=200.0,
                num_sources=2,
                num_graph_facts=1,
                sources_json=json.dumps([{"title": "Core Docs"}]),
            )
        )
    # 1 insufficient
    db.add(
        QueryLog(
            query_id="qry_test_insuf",
            company_id=1,
            user_id=1,
            query_text="Unanswered Question",
            answer_status="insufficient_evidence",
            answerability="NOT_ANSWERABLE",
            verification_confidence="NONE",
            total_latency_ms=50.0,
            retrieval_latency_ms=50.0,
            num_sources=0,
            num_graph_facts=0,
        )
    )
    # 1 unverified
    db.add(
        QueryLog(
            query_id="qry_test_unv",
            company_id=1,
            user_id=2,
            query_text="Unverified Question",
            answer_status="unverified",
            answerability="ANSWERABLE",
            verification_confidence="LOW",
            total_latency_ms=1500.0,
            retrieval_latency_ms=80.0,
            num_sources=1,
            num_graph_facts=0,
        )
    )
    db.commit()

    summary = get_analytics_summary(db, company_id=1, days=30)
    kpis = summary["kpis"]
    assert kpis["total_queries"] == 5
    assert kpis["active_users"] == 2  # user 1 and user 2
    # 3 verified out of 5 total = 60.0%
    assert kpis["verification_rate_pct"] == 60.0
    assert kpis["unanswered_count"] == 1
    assert kpis["active_documents"] == 1
    assert kpis["avg_latency_ms"] > 0

    status_bd = summary["status_breakdown"]
    assert status_bd["verified"] == 3
    assert status_bd["unverified"] == 1
    assert status_bd["insufficient_evidence"] == 1

    db.close()


def test_query_volume_continuous_time_series(analytics_test_env) -> None:
    """Verify get_query_volume_time_series creates seamless daily buckets without missing days."""
    SessionLocal = analytics_test_env["SessionLocal"]
    db = SessionLocal()

    today = datetime.now(timezone.utc)
    # Add a query for today
    db.add(
        QueryLog(
            query_id="qry_vol_today",
            company_id=1,
            user_id=1,
            query_text="Today question",
            answer_status="verified",
            answerability="ANSWERABLE",
            total_latency_ms=800.0,
            created_at=today,
        )
    )
    db.commit()

    series = get_query_volume_time_series(db, company_id=1, days=6)
    # 6 days range should yield 7 days (today + past 6 days)
    assert len(series) == 7
    # All dates in series must have total_queries >= 0 and non-empty date strings
    for pt in series:
        assert "date" in pt
        assert "total_queries" in pt
        assert pt["total_queries"] >= 0

    today_str = today.strftime("%Y-%m-%d")
    today_pt = next((p for p in series if p["date"] == today_str), None)
    assert today_pt is not None
    assert today_pt["total_queries"] >= 1
    assert today_pt["verified_queries"] >= 1

    db.close()


def test_unanswered_analysis_and_top_sources(analytics_test_env) -> None:
    """Verify clustering of missing topics and ranking of cited knowledge sources."""
    SessionLocal = analytics_test_env["SessionLocal"]
    db = SessionLocal()

    # Add 2 unanswered queries with common aspects
    for i in range(2):
        db.add(
            QueryLog(
                query_id=f"qry_unans_{i}",
                company_id=1,
                user_id=1,
                query_text="Who is the primary Okta issuer owner?",
                answer_status="insufficient_evidence",
                answerability="NOT_ANSWERABLE",
                missing_aspects_json=json.dumps(["Okta Domain Issuer", "Identity Ownership"]),
            )
        )

    # Add query with multiple source citations
    db.add(
        QueryLog(
            query_id="qry_src_test",
            company_id=1,
            user_id=1,
            query_text="How to handle rollback?",
            answer_status="verified",
            sources_json=json.dumps([
                {"chunk_id": "c10", "title": "Rollback Semantics Guide"},
                {"chunk_id": "c11", "title": "Rollback Semantics Guide"},
                {"chunk_id": "c20", "title": "Helm Operations"},
            ]),
        )
    )
    db.commit()

    # Test unanswered analysis
    unans_report = get_unanswered_analysis(db, company_id=1)
    assert unans_report["total_unanswered"] == 2
    assert len(unans_report["common_unanswered_queries"]) == 1
    assert unans_report["common_unanswered_queries"][0]["count"] == 2
    assert any(t["topic"] == "Okta Domain Issuer" for t in unans_report["top_missing_topics"])

    # Test top sources
    top_srcs = get_top_sources(db, company_id=1)
    assert len(top_srcs) >= 2
    assert top_srcs[0]["document_title"] == "Rollback Semantics Guide"
    assert top_srcs[0]["citation_count"] == 1
    assert top_srcs[0]["distinct_chunks"] == 2  # c10 and c11

    db.close()


def test_query_history_pagination_and_filtering(analytics_test_env) -> None:
    """Verify get_query_history respects page_size, page offset, search filter, and status filter."""
    SessionLocal = analytics_test_env["SessionLocal"]
    db = SessionLocal()

    for i in range(15):
        st = "verified" if i % 2 == 0 else "unverified"
        topic = "Security Policy" if i < 10 else "Database Hook"
        db.add(
            QueryLog(
                query_id=f"qry_hist_{i}",
                company_id=1,
                user_id=1,
                query_text=f"Question {i} about {topic}",
                answer_status=st,
                answerability="ANSWERABLE",
                total_latency_ms=100.0 * (i + 1),
            )
        )
    db.commit()

    # 1. Page 1 with page_size=5
    p1 = get_query_history(db, company_id=1, page=1, page_size=5)
    assert p1["total"] == 15
    assert len(p1["queries"]) == 5
    assert p1["total_pages"] == 3
    assert p1["page"] == 1

    # 2. Page 2
    p2 = get_query_history(db, company_id=1, page=2, page_size=5)
    assert len(p2["queries"]) == 5
    assert p2["queries"][0]["query_id"] != p1["queries"][0]["query_id"]

    # 3. Status filter = verified (8 items: 0,2,4,6,8,10,12,14)
    v_hist = get_query_history(db, company_id=1, status="verified", page_size=20)
    assert v_hist["total"] == 8
    assert all(q["answer_status"] == "verified" for q in v_hist["queries"])

    # 4. Search filter = "Database" (5 items)
    db_hist = get_query_history(db, company_id=1, search="database", page_size=20)
    assert db_hist["total"] == 5
    assert all("database" in q["query_text"].lower() for q in db_hist["queries"])

    db.close()


def test_strict_cross_company_analytics_isolation(analytics_test_env) -> None:
    """Verify Company 2 cannot view Company 1's query telemetry, volume, or history."""
    SessionLocal = analytics_test_env["SessionLocal"]
    client = analytics_test_env["client"]
    db = SessionLocal()

    # Seed 3 queries for Company 1
    for i in range(3):
        db.add(
            QueryLog(
                query_id=f"qry_comp1_{i}",
                company_id=1,
                user_id=1,
                query_text=f"Acme Confidential Query {i}",
                answer_status="verified",
                total_latency_ms=500.0,
            )
        )
    # Seed 1 query for Company 2
    db.add(
        QueryLog(
            query_id="qry_comp2_0",
            company_id=2,
            user_id=3,
            query_text="Nexus Confidential Query",
            answer_status="verified",
            total_latency_ms=900.0,
        )
    )
    db.commit()
    db.close()

    c1_cookies, c1_headers = _auth_headers(user_id=1, company_id=1)
    c2_cookies, c2_headers = _auth_headers(user_id=3, company_id=2)

    # 1. Company 1 requests summary -> shows 3 total queries
    res_s1 = client.get("/company/analytics/summary", cookies=c1_cookies, headers=c1_headers)
    assert res_s1.status_code == 200
    data_s1 = res_s1.json()
    assert data_s1["company_id"] == 1
    assert data_s1["kpis"]["total_queries"] == 3

    # 2. Company 2 requests summary -> shows EXACTLY 1 total query (ZERO leak of Company 1)
    res_s2 = client.get("/company/analytics/summary", cookies=c2_cookies, headers=c2_headers)
    assert res_s2.status_code == 200
    data_s2 = res_s2.json()
    assert data_s2["company_id"] == 2
    assert data_s2["kpis"]["total_queries"] == 1

    # 3. Company 2 requests history -> only sees its own query
    res_h2 = client.get("/company/analytics/history", cookies=c2_cookies, headers=c2_headers)
    assert res_h2.status_code == 200
    data_h2 = res_h2.json()
    assert data_h2["total"] == 1
    assert data_h2["queries"][0]["query_text"] == "Nexus Confidential Query"
    assert "Acme" not in json.dumps(data_h2)


def test_analytics_api_endpoints_and_unauthorized_rejection(analytics_test_env) -> None:
    """Verify all analytics endpoints reject unauthenticated requests and return structured JSON."""
    client = analytics_test_env["client"]
    endpoints = [
        "/company/analytics/summary",
        "/company/analytics/volume",
        "/company/analytics/quality",
        "/company/analytics/latency",
        "/company/analytics/unanswered",
        "/company/analytics/sources",
        "/company/analytics/history",
    ]

    # Unauthenticated requests must receive 401 Unauthorized
    for ep in endpoints:
        res = client.get(ep)
        assert res.status_code == 401

    # Authenticated user calls all endpoints successfully
    c1_cookies, c1_headers = _auth_headers(user_id=1, company_id=1)
    for ep in endpoints:
        res = client.get(ep, cookies=c1_cookies, headers=c1_headers)
        assert res.status_code == 200
        data = res.json()
        assert isinstance(data, dict)


def test_empty_dataset_analytics_safety(analytics_test_env) -> None:
    """Verify analytics endpoints behave safely on empty company datasets without zero division."""
    SessionLocal = analytics_test_env["SessionLocal"]
    client = analytics_test_env["client"]
    db = SessionLocal()

    # Company 2 has Charlie Nexus (user 3), but 0 queries and 0 documents
    c2_cookies, c2_headers = _auth_headers(user_id=3, company_id=2)

    # 1. Summary
    res = client.get("/company/analytics/summary", cookies=c2_cookies, headers=c2_headers)
    assert res.status_code == 200
    sum_data = res.json()
    assert sum_data["total_queries"] == 0
    assert sum_data["verification_rate"] == 0.0
    assert sum_data["active_users"] == 0
    assert sum_data["avg_total_latency_ms"] == 0.0
    assert sum_data["p95_total_latency_ms"] == 0.0
    assert sum_data["unanswered_queries"] == 0
    assert sum_data["total_documents"] == 0
    assert sum_data["total_chunks"] == 0
    assert sum_data["kpis"]["total_queries"] == 0
    assert sum_data["kpis"]["verification_rate_pct"] == 0.0

    # 2. Quality
    res_q = client.get("/company/analytics/quality", cookies=c2_cookies, headers=c2_headers)
    assert res_q.status_code == 200
    q_data = res_q.json()
    assert q_data["total_queries"] == 0
    assert q_data["answer_quality"]["verified"]["count"] == 0
    assert q_data["answer_quality"]["verified"]["percentage"] == 0.0
    assert q_data["answerability"]["answerable"]["count"] == 0
    assert q_data["answerability"]["unanswerable"]["percentage"] == 0.0

    # 3. Latency
    res_lat = client.get("/company/analytics/latency", cookies=c2_cookies, headers=c2_headers)
    assert res_lat.status_code == 200
    lat_data = res_lat.json()
    assert lat_data["sample_size"] == 0
    assert lat_data["total_latency"]["count"] == 0
    assert lat_data["retrieval_latency"]["count"] == 0
    assert lat_data["verification_latency"]["count"] == 0

    # 4. Unanswered
    res_u = client.get("/company/analytics/unanswered", cookies=c2_cookies, headers=c2_headers)
    assert res_u.status_code == 200
    u_data = res_u.json()
    assert u_data["total_unanswered"] == 0
    assert u_data["unanswered_questions"] == []
    assert u_data["common_missing_topics"] == []

    # 5. Top Sources
    res_src = client.get("/company/analytics/sources", cookies=c2_cookies, headers=c2_headers)
    assert res_src.status_code == 200
    assert res_src.json()["sources"] == []

    # 6. History
    res_h = client.get("/company/analytics/history", cookies=c2_cookies, headers=c2_headers)
    assert res_h.status_code == 200
    h_data = res_h.json()
    assert h_data["total"] == 0
    assert h_data["total_pages"] == 1
    assert h_data["pagination"]["total"] == 0
    assert h_data["queries"] == []

    db.close()


def test_partially_missing_telemetry_and_zero_denominator(analytics_test_env) -> None:
    """Verify system handles missing retrieval telemetry without fabricating values or dividing by zero."""
    SessionLocal = analytics_test_env["SessionLocal"]
    db = SessionLocal()

    # Query with missing retrieval_ms in timings_ms but retrieval_total_ms in diagnostics
    qid1 = record_query_log(
        session_factory=SessionLocal,
        company_id=1,
        user_id=1,
        query_text="Legacy recorded query without explicit retrieval_ms",
        result_data={
            "verified": True,
            "verification_confidence": "HIGH",
            "answerability": "ANSWERABLE",
            "sufficient_evidence": True,
            "sources": [{"chunk_id": "c1", "title": "Doc A", "score": 0.9}],
            "diagnostics": {
                "timings_ms": {
                    "total_ms": 1100.0,
                    "retrieval_total_ms": 95.0,  # Alternate key from hybrid retriever
                    "verification_ms": 210.0,
                }
            },
        },
    )
    assert qid1 is not None

    # Check that retrieval_latency_ms was recovered from retrieval_total_ms
    saved_log = db.query(QueryLog).filter(QueryLog.query_id == qid1).first()
    assert saved_log is not None
    assert saved_log.retrieval_latency_ms == 95.0
    assert saved_log.verification_latency_ms == 210.0

    # Query with completely missing timings
    qid2 = record_query_log(
        session_factory=SessionLocal,
        company_id=1,
        user_id=1,
        query_text="Legacy query with zero timings",
        result_data={
            "verified": False,
            "answerability": "NOT_ANSWERABLE",
            "sufficient_evidence": False,
        },
    )
    assert qid2 is not None
    saved_log2 = db.query(QueryLog).filter(QueryLog.query_id == qid2).first()
    assert saved_log2 is not None
    assert saved_log2.retrieval_latency_ms == 0.0

    # In latency calculation, zero values are filtered out so they do not skew genuine P95 percentiles
    lat_metrics = get_latency_metrics(db, company_id=1)
    assert lat_metrics["retrieval_latency"]["count"] >= 1
    # P95 should be positive and not 0.0 because 0.0 missing values are excluded
    assert lat_metrics["retrieval_latency"]["p95"] > 0.0

    db.close()


def test_populated_dataset_field_alignments(analytics_test_env) -> None:
    """Verify backend API responses align with frontend contract and aliases."""
    client = analytics_test_env["client"]
    c1_cookies, c1_headers = _auth_headers(user_id=1, company_id=1)

    # Summary
    res = client.get("/company/analytics/summary", cookies=c1_cookies, headers=c1_headers)
    assert res.status_code == 200
    data = res.json()
    assert "total_queries" in data
    assert "verification_rate" in data
    assert "active_users" in data
    assert "p95_total_latency_ms" in data
    assert "avg_total_latency_ms" in data
    assert "unanswered_queries" in data
    assert "total_documents" in data
    assert "total_chunks" in data
    assert "kpis" in data

    # Quality
    res_q = client.get("/company/analytics/quality", cookies=c1_cookies, headers=c1_headers)
    assert res_q.status_code == 200
    q_data = res_q.json()
    assert "answer_quality" in q_data
    assert "answerability" in q_data
    for status in ["verified", "partially_verified", "insufficient_evidence", "unverified", "rate_limited"]:
        assert status in q_data["answer_quality"]
        assert "count" in q_data["answer_quality"][status]
        assert "percentage" in q_data["answer_quality"][status]
    for ans in ["answerable", "partially_answerable", "unanswerable", "unclassified"]:
        assert ans in q_data["answerability"]
        assert "count" in q_data["answerability"][ans]
        assert "percentage" in q_data["answerability"][ans]


def test_answerability_telemetry_accounting_and_edge_cases(analytics_test_env) -> None:
    """Verify answerability accounting across empty, complete, and mixed unclassified datasets."""
    SessionLocal = analytics_test_env["SessionLocal"]
    client = analytics_test_env["client"]
    db = SessionLocal()

    # 1. Empty dataset for non-existent company
    empty_dist = get_answer_quality_distribution(db, company_id=999)
    assert empty_dist["total_queries"] == 0
    assert empty_dist["answerability"]["answerable"]["count"] == 0
    assert empty_dist["answerability"]["answerable"]["percentage"] == 0.0
    assert empty_dist["answerability"]["partially_answerable"]["count"] == 0
    assert empty_dist["answerability"]["unanswerable"]["count"] == 0
    assert empty_dist["answerability"]["unclassified"]["count"] == 0

    # 2. Dedicated company 3 for controlled accounting validation
    now = datetime.now(timezone.utc)
    db.add(Company(id=3, name="Gamma Corp"))
    db.add(User(id=30, company_id=3, email="audit@gamma.com", name="Audit User", password_hash="dummy", role="admin"))
    db.commit()

    # Seed 5 ANSWERABLE, 3 PARTIALLY_ANSWERABLE, 2 NOT_ANSWERABLE, 2 UNCLASSIFIED (NULL and custom)
    test_queries = [
        ("qry_acc_1", "ANSWERABLE", "verified"),
        ("qry_acc_2", "ANSWERABLE", "verified"),
        ("qry_acc_3", "ANSWERABLE", "rate_limited"),
        ("qry_acc_4", "ANSWERABLE", "unverified"),
        ("qry_acc_5", "ANSWERABLE", "verified"),
        ("qry_acc_6", "PARTIALLY_ANSWERABLE", "partially_verified"),
        ("qry_acc_7", "PARTIALLY_ANSWERABLE", "partially_verified"),
        ("qry_acc_8", "PARTIALLY_ANSWERABLE", "rate_limited"),
        ("qry_acc_9", "NOT_ANSWERABLE", "insufficient_evidence"),
        ("qry_acc_10", "NOT_ANSWERABLE", "insufficient_evidence"),
        ("qry_acc_11", "", "unverified"),  # Empty string in DB
        ("qry_acc_12", "MALFORMED_STATUS", "unverified"),  # Unknown/malformed string
    ]

    for qid, ans, st in test_queries:
        db.add(
            QueryLog(
                query_id=qid,
                company_id=3,
                user_id=30,
                query_text=f"Question {qid}",
                answer_status=st,
                answerability=ans,
                verification_confidence="HIGH" if st == "verified" else "LOW",
                total_latency_ms=1000.0,
                retrieval_latency_ms=50.0,
                num_sources=1,
                num_graph_facts=1,
                created_at=now - timedelta(hours=1),
            )
        )
    db.commit()

    # Add a query outside the 30-day window (60 days ago) to test date filter isolation
    db.add(
        QueryLog(
            query_id="qry_acc_old",
            company_id=3,
            user_id=30,
            query_text="Old Question",
            answer_status="verified",
            answerability="ANSWERABLE",
            verification_confidence="HIGH",
            total_latency_ms=1000.0,
            retrieval_latency_ms=50.0,
            num_sources=1,
            num_graph_facts=1,
            created_at=now - timedelta(days=60),
        )
    )
    db.commit()

    # Verify 30-day window metrics
    res_30 = get_answer_quality_distribution(db, company_id=3, days=30)
    assert res_30["total_queries"] == 12  # excludes the 60-day-old query

    ans_map = res_30["answerability"]
    assert ans_map["answerable"]["count"] == 5
    assert ans_map["partially_answerable"]["count"] == 3
    assert ans_map["unanswerable"]["count"] == 2
    assert ans_map["unclassified"]["count"] == 2

    # Verify percentages use total_queries (12) strictly as denominator
    assert ans_map["answerable"]["percentage"] == round(5 / 12 * 100, 1)  # 41.7%
    assert ans_map["partially_answerable"]["percentage"] == round(3 / 12 * 100, 1)  # 25.0%
    assert ans_map["unanswerable"]["percentage"] == round(2 / 12 * 100, 1)  # 16.7%
    assert ans_map["unclassified"]["percentage"] == round(2 / 12 * 100, 1)  # 16.7%

    # Verify sum of counts exactly equals total_queries
    total_counted = sum(b["count"] for b in ans_map.values())
    assert total_counted == 12

    # Verify HTTP endpoint with auth cookies
    c3_cookies, c3_headers = _auth_headers(user_id=30, company_id=3)
    res_http = client.get("/company/analytics/quality?days=30", cookies=c3_cookies, headers=c3_headers)
    assert res_http.status_code == 200
    http_data = res_http.json()
    assert http_data["total_queries"] == 12
    assert http_data["answerability"]["answerable"]["count"] == 5
    assert http_data["answerability"]["partially_answerable"]["count"] == 3
    assert http_data["answerability"]["unanswerable"]["count"] == 2
    assert http_data["answerability"]["unclassified"]["count"] == 2

    # Verify tenant isolation: company 1 must not see company 3's queries
    c1_cookies, c1_headers = _auth_headers(user_id=1, company_id=1)
    res_c1 = client.get("/company/analytics/quality?days=30", cookies=c1_cookies, headers=c1_headers)
    assert res_c1.status_code == 200
    c1_data = res_c1.json()
    assert c1_data["total_queries"] != 12

    db.close()

