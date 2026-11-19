"""Phase 5 tests for live KG ACCEPT/REVIEW handling, unified Experts/Decisions/Risks, and auth."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.config import load_settings
from app.main import create_app
from app.services.corpus_utils import load_deduplicated_cleaned_documents
from app.services.decisions_service import (
    build_decisions_catalog,
    extract_decision_rationale,
    get_decision_status,
)
from app.services.experts_service import (
    build_experts_catalog,
    filter_experts_catalog,
    find_experts_for_query,
)
from app.services.risks_service import (
    assess_risk_priority,
    build_risks_catalog,
    calculate_risk_score,
    get_risk_safeguards,
    get_risk_tier,
)

_DEV_SECRET = "dev-phase5-secret-key-at-least-32-chars-long"


def _build_settings(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    cleaned_docs_path: Path | None = None,
):
    db_path = tmp_path / "phase5_accounts.db"
    monkeypatch.setenv("MEMORA_ENV", "development")
    monkeypatch.setenv("MEMORA_SECRET_KEY", _DEV_SECRET)
    monkeypatch.setenv("MEMORA_DATABASE_PATH", str(db_path))
    monkeypatch.setenv("MEMORA_EMAIL_DEV_DIR", str(tmp_path / "dev_emails"))
    monkeypatch.setenv("MEMORA_REQUIRE_EMAIL_VERIFICATION", "false")
    monkeypatch.setenv("NEO4J_URI", "")
    monkeypatch.setenv("NEO4J_USER", "")
    monkeypatch.setenv("NEO4J_PASSWORD", "")
    monkeypatch.setenv("GROQ_API_KEY", "")
    settings = load_settings(env_path=Path("__nonexistent__.env"))
    if cleaned_docs_path is not None:
        settings = settings.__class__(
            **{**settings.__dict__, "cleaned_docs_path": cleaned_docs_path}
        )
    return settings


class _FakeKGStore:
    """Fake KG store testing ACCEPT/REVIEW filtering and defense in depth."""

    def health(self) -> dict[str, Any]:
        return {"quarantined_count": 2}

    def list_entities(self, *, include_review: bool = False, limit: int = 200) -> tuple[list[dict[str, Any]], str]:
        items = [
            {
                "entity_id": "E001",
                "canonical_name": "Jane Doe",
                "entity_type": "PERSON",
                "validation_status": "ACCEPT",
                "source_doc_id": "doc_1",
            },
            # Defense-in-depth test: even if a REVIEW item leaked from storage, services must drop it.
            {
                "entity_id": "E_QUARANTINED",
                "canonical_name": "Unverified Leak",
                "entity_type": "PERSON",
                "validation_status": "REVIEW",
                "source_doc_id": "doc_1",
            },
        ]
        if include_review:
            return items[:limit], "networkx_fallback"
        return items[:limit], "networkx_fallback"

    def search_relationships(
        self,
        *,
        include_review: bool = False,
        top_k: int = 200,
    ) -> tuple[list[dict[str, Any]], str]:
        rels = [
            {
                "relationship_id": "R001",
                "source_entity_id": "E001",
                "source": "Jane Doe",
                "source_type": "PERSON",
                "relationship": "OWNS",
                "target": "Deployment Checklists",
                "validation_status": "ACCEPT",
                "source_document": "ADR-12: Deployment Checklists",
                "source_doc_id": "doc_1",
                "source_chunk_id": "doc_1_0",
                "evidence": "Jane Doe owns the deployment checklist runbook.",
            },
            {
                "relationship_id": "R_QUARANTINED",
                "source_entity_id": "E_QUARANTINED",
                "source": "Unverified Leak",
                "source_type": "PERSON",
                "relationship": "OWNS",
                "target": "Secret Scope",
                "validation_status": "REVIEW",
                "source_document": "Unverified Note",
                "source_doc_id": "doc_1",
                "source_chunk_id": "doc_1_0",
                "evidence": "Must never appear as accepted knowledge.",
            },
        ]
        return rels[:top_k], "networkx_fallback"


def test_domain_services_unit_dedup_review_exclusion_and_provenance(tmp_path: Path) -> None:
    """Verify duplicate doc_id deduplication, REVIEW exclusion, and heuristic scoring."""
    docs_df = pd.DataFrame(
        [
            {
                "doc_id": "doc_1",
                "source_type": "Architecture Decision",
                "title": "ADR-12: Rollout & Resilience",
                "content": (
                    "Document Owner: Jane Doe\n"
                    "Decision Log:\n"
                    "2026-02-01 (Jane Doe): Approved automatic rollback on repeated 5xx outage spikes because sustained gateway timeout degrades production SLO.\n"
                    "Repeated OOM eviction failure under resource pressure causes persistent 503 outage for enterprise customers.\n"
                    "Mitigation: Enable eviction backpressure and circuit-breaker rollback."
                ),
            },
            # Exact duplicate doc_id must be dropped by load_deduplicated_cleaned_documents
            {
                "doc_id": "doc_1",
                "source_type": "Architecture Decision",
                "title": "ADR-12: Rollout & Resilience",
                "content": "Document Owner: Jane Doe\nRepeated OOM eviction failure causes 503 outage.",
            },
        ]
    )
    parquet_path = tmp_path / "dup_cleaned.parquet"
    docs_df.to_parquet(parquet_path, index=False)
    dedup_df, raw_count = load_deduplicated_cleaned_documents(parquet_path)
    assert raw_count == 2
    assert len(dedup_df) == 1
    chunks_df = pd.DataFrame(
        [
            {
                "chunk_id": "doc_1_0",
                "doc_id": "doc_1",
                "chunk_index": 0,
                "content": "Approved automatic rollback on repeated 5xx outage spikes. Repeated OOM eviction failure under resource pressure causes persistent 503 outage.",
            }
        ]
    )
    fake_kg = _FakeKGStore()

    experts = build_experts_catalog(dedup_df, kg_store=fake_kg)  # type: ignore[arg-type]
    assert len(experts) == 1
    assert experts[0]["name"] == "Jane Doe"
    assert experts[0]["kg_verified"] is True
    assert experts[0]["entity_id"] == "E001"
    assert "Document Owner" in experts[0]["roles"]
    assert "KG Owner" in experts[0]["roles"]
    assert all(ev["validation_status"] != "REVIEW" for ev in experts[0]["evidence"])
    assert not filter_experts_catalog(experts, query="Unverified Leak")

    decisions = build_decisions_catalog(dedup_df, chunks_df=chunks_df, kg_store=fake_kg)  # type: ignore[arg-type]
    assert len(decisions) == 1
    assert decisions[0]["doc_id"] == "doc_1"
    assert decisions[0]["chunk_id"] == "doc_1_0"
    assert decisions[0]["status"] == "APPROVED"
    assert "because sustained gateway timeout" in (decisions[0]["rationale"] or "")
    assert decisions[0]["linked_entity_ids"] == ["E001"]
    assert decisions[0]["linked_relationship_ids"] == ["R001"]

    risks = build_risks_catalog(dedup_df, chunks_df=chunks_df, kg_store=fake_kg)  # type: ignore[arg-type]
    assert len(risks) >= 1
    oom_risk = next(r for r in risks if "Repeated OOM eviction failure" in r["risk"])
    assert oom_risk["doc_id"] == "doc_1"
    assert oom_risk["chunk_id"] == "doc_1_0"
    assert oom_risk["linked_entity_ids"] == ["E001"]
    assert oom_risk["linked_relationship_ids"] == ["R001"]
    assert all("R_QUARANTINED" not in r["linked_relationship_ids"] for r in risks)
    assert all("E_QUARANTINED" not in r["linked_entity_ids"] for r in risks)
    assert oom_risk["priority_score"] >= 65
    assert oom_risk["priority_level"] in {"High", "Critical"}
    assert "Heuristic" in oom_risk["scoring_method"]

    # Riddhita helper preservation checks
    assert get_decision_status("Architecture approval pending legal signoff") == "PENDING"
    assert get_decision_status("Final decision: chose automated rollback") == "RECORDED"
    assert extract_decision_rationale("Chose Redis because latency was low.") == "Chose Redis because latency was low."
    score = calculate_risk_score(3, 2, 3)
    assert score == 11
    assert get_risk_tier(score) == "HIGH"
    assert len(get_risk_safeguards("HIGH")) == 4
    prio = assess_risk_priority("SEV-1 sustained outage", "SEV-1 repeated outage data loss", "SEV-1")
    assert prio["priority_level"] == "Critical"

    # Riddhita query-mode expert retrieval strictly enforces ACCEPT
    class _FakeHybrid:
        def search(self, query: str, **kwargs) -> dict[str, Any]:
            return {
                "verified_graph_facts": [
                    {
                        "source_entity_id": "E001",
                        "relationship_id": "R001",
                        "source": "Support",
                        "relationship": "OWNS",
                        "target": "Hosted Updates",
                        "validation_status": "ACCEPT",
                        "source_doc_id": "doc_1",
                        "source_chunk_id": "doc_1_0",
                        "evidence": "Support owns hosted updates.",
                    },
                    {
                        "source_entity_id": "E006",
                        "relationship_id": "R025",
                        "source": "Quarantined Owner",
                        "relationship": "OWNS",
                        "target": "Unverified",
                        "validation_status": "REVIEW",
                    },
                ]
            }

    q_res = find_experts_for_query("Who owns hosted updates?", hybrid_retriever=_FakeHybrid())  # type: ignore[arg-type]
    assert q_res["status"] == "SUCCESS"
    assert len(q_res["experts"]) == 1
    assert q_res["experts"][0]["expert"] == "Support"


def test_real_corpus_dedup_and_domain_graph_endpoints_e2e(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify live FastAPI /experts, /decisions, /risks, /graph/* auth, 403 isolation, and REVIEW exclusion."""
    settings = _build_settings(monkeypatch, tmp_path)
    dedup_df, raw_count = load_deduplicated_cleaned_documents(settings.cleaned_docs_path)
    assert raw_count > len(dedup_df)
    assert (dedup_df["doc_id"] == "dsid_6df52fdb96ae4edcb76464738bca3340").sum() == 1

    app = create_app(settings=settings)
    with TestClient(app) as client:
        # 1. All Phase 5 and Graph endpoints require authentication
        for path in ("/experts", "/decisions", "/risks", "/graph/entities", "/graph/relationships"):
            assert client.get(path).status_code == 401
            assert "error" in client.get(path).json()

        # Check startup cache summary on /health
        health = client.get("/health").json()
        assert health["phase"] == "phase-5-ui-services"
        assert health["domain_catalog_initialized"] is True
        assert health["domain_catalog"]["available"] is True
        assert health["domain_catalog"]["deduplicated_documents_count"] == len(dedup_df)
        assert health["domain_catalog"]["raw_documents_count"] == raw_count

        # Register Alpha Corp and Beta Corp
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

        assert client.post(
            "/auth/login",
            json={"email": "alice@alpha.test", "password": "StrongPass123!"},
        ).status_code == 200

        # 2. Cross-company 403 enforcement via query param and X-Company-ID header
        for endpoint in ("/experts", "/decisions", "/risks", "/graph/entities", "/graph/relationships"):
            assert client.get(f"{endpoint}?company_id={company_b_id}").status_code == 403
            assert (
                client.get(endpoint, headers={"X-Company-ID": str(company_b_id)}).status_code
                == 403
            )

        # 3. Live KG ACCEPT vs REVIEW separation
        accept_entities = client.get("/graph/entities").json()
        all_entities = client.get("/graph/entities?include_review=true").json()
        assert accept_entities["count"] == 25
        assert all_entities["count"] == 27
        assert all(item["validation_status"] == "ACCEPT" for item in accept_entities["entities"])
        review_entity_ids = {
            item["entity_id"]
            for item in all_entities["entities"]
            if item["validation_status"] == "REVIEW"
        }
        assert review_entity_ids == {"E006", "E018"}

        accept_rels = client.get("/graph/relationships").json()
        all_rels = client.get("/graph/relationships?include_review=true").json()
        assert accept_rels["count"] == 33
        assert all_rels["count"] == 35
        assert all(item["validation_status"] == "ACCEPT" for item in accept_rels["relationships"])
        review_rel_ids = {
            item["relationship_id"]
            for item in all_rels["relationships"]
            if item["validation_status"] == "REVIEW"
        }
        assert len(review_rel_ids) == 2

        # 4. /experts contract, provenance, CORS credentials header, and REVIEW quarantine check
        experts_resp = client.get("/experts", headers={"Origin": "http://localhost:5173"})
        assert experts_resp.status_code == 200
        assert experts_resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert experts_resp.headers.get("access-control-allow-credentials") == "true"
        experts_data = experts_resp.json()
        assert experts_data["workspace_company_id"] == company_a_id
        assert experts_data["kg_review_excluded"] is True
        assert experts_data["total"] == len(experts_data["experts"]) > 0
        for expert in experts_data["experts"]:
            assert expert["name"]
            assert isinstance(expert["roles"], list)
            assert isinstance(expert["evidence"], list) and len(expert["evidence"]) == expert["evidence_count"]
            assert expert.get("entity_id") not in review_entity_ids
            for ev in expert["evidence"]:
                assert "document_title" in ev and "role" in ev and "context" in ev
                assert ev.get("validation_status") != "REVIEW"
                assert ev.get("entity_id") not in review_entity_ids
                assert ev.get("relationship_id") not in review_rel_ids

        # Verified KG owners like Support are present cleanly
        assert any(item["name"] == "Support" and item["kg_verified"] is True for item in experts_data["experts"])
        assert client.get("/experts?q=Support").json()["total"] >= 1

        # 5. /decisions contract & provenance check
        decisions_resp = client.get("/decisions")
        assert decisions_resp.status_code == 200
        decisions_data = decisions_resp.json()
        assert decisions_data["workspace_company_id"] == company_a_id
        assert decisions_data["kg_review_excluded"] is True
        assert decisions_data["total"] == len(decisions_data["decisions"]) > 0
        sample_dec = decisions_data["decisions"][0]
        for key in ("id", "title", "decision", "category", "evidence", "doc_id"):
            assert key in sample_dec
        for dec in decisions_data["decisions"]:
            assert not set(dec.get("linked_entity_ids", [])).intersection(review_entity_ids)
            assert not set(dec.get("linked_relationship_ids", [])).intersection(review_rel_ids)

        # 6. /risks contract, heuristic scoring, deduplication & provenance check
        risks_resp = client.get("/risks")
        assert risks_resp.status_code == 200
        risks_data = risks_resp.json()
        assert risks_data["workspace_company_id"] == company_a_id
        assert risks_data["kg_review_excluded"] is True
        assert risks_data["total"] == len(risks_data["risks"]) > 0
        sample_risk = risks_data["risks"][0]
        for key in (
            "id",
            "title",
            "risk",
            "category",
            "status",
            "impact",
            "mitigation",
            "evidence",
            "doc_id",
            "priority_score",
            "priority_level",
            "score_breakdown",
            "priority_reason",
            "scoring_method",
        ):
            assert key in sample_risk
        for risk in risks_data["risks"]:
            assert not set(risk.get("linked_entity_ids", [])).intersection(review_entity_ids)
            assert not set(risk.get("linked_relationship_ids", [])).intersection(review_rel_ids)

        filtered_risks = client.get("/risks?priority_level=Critical").json()
        assert all(r["priority_level"] == "Critical" for r in filtered_risks["risks"])

        catalog_ref = app.state.domain_catalog
        assert client.get("/experts?q=Support").json()["total"] >= 1
        assert app.state.domain_catalog is catalog_ref
        assert app.state.domain_catalog.available is True


def test_missing_dataset_returns_graceful_503(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Missing cleaned corpus degrades domain endpoints to 503 without crashing app startup."""
    missing_parquet = tmp_path / "does_not_exist.parquet"
    settings = _build_settings(monkeypatch, tmp_path, cleaned_docs_path=missing_parquet)
    app = create_app(settings=settings)
    with TestClient(app) as client:
        assert client.get("/health").json()["domain_catalog"]["available"] is False
        client.post(
            "/auth/register",
            json={
                "name": "Alice",
                "company_name": "Alpha Corp",
                "email": "alice@alpha.test",
                "password": "StrongPass123!",
            },
        )
        client.post(
            "/auth/login",
            json={"email": "alice@alpha.test", "password": "StrongPass123!"},
        )
        for endpoint in ("/experts", "/decisions", "/risks"):
            resp = client.get(endpoint)
            assert resp.status_code == 503
            assert "error" in resp.json()
