"""Comprehensive automated test suite for MEMORA Phase 6: Controlled KG Expansion.

Verifies:
1. Temporal noise filtering (TIME entities eliminated).
2. Entity cleaning and syntax noise exclusion.
3. Salience frequency thresholding and deduplication.
4. Curated entity overlap detection and preservation of core IDs (E001-E027).
5. Relational synthesis linking entities to decisions, risks, and experts.
6. KnowledgeGraphStore backward compatibility (include_expanded=False vs True).
7. API endpoints (GET /graph/entities, GET /graph/relationships, GET /graph/overview, GET /graph/expansion/summary).
8. Multi-tenant isolation and security enforcement.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.models import Company, User
from app.main import create_app
from app.retrieval.graph_store import KnowledgeGraphStore
from app.services.domain_catalog import DomainCatalog
from app.services.kg_expansion import (
    STOP_WORDS,
    VALID_ENTITY_TYPES,
    clean_entity_string,
    expand_knowledge_graph,
    is_valid_candidate_entity,
)
from app.services.security import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    sign_csrf_token,
    sign_session_token,
)


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    """Fixture providing isolated Settings in development mode with test DB."""
    db_file = tmp_path / "test_accounts.db"
    return Settings(
        env="development",
        secret_key="phase6-kg-expansion-test-secret-at-least-32-chars",
        database_path=db_file,
    )


@pytest.fixture
def auth_client_and_user(test_settings: Settings):
    """Fixture providing an authenticated TestClient and associated user/company."""
    app = create_app(settings=test_settings)
    with TestClient(app) as client:
        session_factory = app.state.session_factory

        with session_factory() as session:
            company = Company(
                name="KG Expansion Test Corp",
            )
            session.add(company)
            session.commit()
            session.refresh(company)

            user = User(
                email="researcher@kgexpansion.com",
                password_hash="mock_hash_for_test",
                name="KG Researcher",
                role="admin",
                company_id=company.id,
                email_verified=True,
            )
            session.add(user)
            session.commit()
            session.refresh(user)

            user_id = user.id
            company_id = company.id

        secret = app.state.session_secret
        token = sign_session_token(
            user_id=user_id,
            company_id=company_id,
            session_version=1,
            secret_key=secret,
        )
        csrf = sign_csrf_token(
            user_id=user_id,
            session_version=1,
            secret_key=secret,
        )
        client.cookies.set(SESSION_COOKIE_NAME, token)
        client.cookies.set(CSRF_COOKIE_NAME, csrf)
        client.headers.update({CSRF_HEADER_NAME: csrf})

        yield client, user_id, company_id


def test_clean_entity_string_and_validation():
    """Verify string normalization and noise rejection rules."""
    # Markdown & bullet stripping
    assert clean_entity_string("- Gateway") == "Gateway"
    assert clean_entity_string("+ Slack") == "Slack"
    assert clean_entity_string("**KMS**") == "KMS"
    assert clean_entity_string("`API`") == "API"
    assert clean_entity_string("   ") == ""
    assert clean_entity_string(None) == ""

    # Candidate validation
    assert is_valid_candidate_entity("API", "api", "TECHNOLOGY") is True
    assert is_valid_candidate_entity("Markus Klein", "markus klein", "PERSON") is True
    assert is_valid_candidate_entity("Customer Success", "customer success", "TEAM") is True

    # Rejection of stopwords, numbers, code artifacts
    assert is_valid_candidate_entity("today", "today", "TIME") is False
    assert is_valid_candidate_entity("123", "123", "TECHNOLOGY") is False
    assert is_valid_candidate_entity("http://example.com", "http://example.com", "TECH") is False
    assert is_valid_candidate_entity("--out", "--out", "TECHNOLOGY") is False
    assert is_valid_candidate_entity("template.json", "template.json", "TECHNOLOGY") is False

    # PERSON validation: invalid titles / lowercase rejected
    assert is_valid_candidate_entity("Document Owner", "document owner", "PERSON") is False
    assert is_valid_candidate_entity("markus klein", "markus klein", "PERSON") is False
    assert is_valid_candidate_entity("SingleName", "singlename", "PERSON") is False


def test_controlled_kg_expansion_from_real_parquet(test_settings: Settings):
    """Verify expansion over the real corpus MEMORA_entities.parquet."""
    assert test_settings.entities_parquet_path.is_file(), "Parquet must exist"

    kg_store = KnowledgeGraphStore.from_config(
        entities_csv=test_settings.graph_entities_csv,
        relationships_csv=test_settings.graph_relationships_csv,
        neo4j_configured=False,
    )
    initial_curated_entities = len(kg_store._entities)
    initial_curated_rels = len(kg_store._relationships)
    assert initial_curated_entities == 27
    assert initial_curated_rels == 35

    # Mock domain catalog for fast isolated testing
    mock_catalog = DomainCatalog(
        decisions=[
            {
                "id": "dec_test_01",
                "title": "Adopt KMS and SRE alerting",
                "decision": "The engineering team approved standardizing on KMS encryption and SRE runbooks.",
                "doc_id": "doc_test_1",
                "chunk_id": "doc_test_1_c1",
            }
        ],
        risks=[
            {
                "id": "risk_test_01",
                "title": "GPU Allocation Timeout and Latency",
                "risk": "GPU allocation timeout during high traffic causing latency spikes.",
                "severity": "Critical",
                "priority_level": "Critical",
                "doc_id": "doc_test_2",
                "chunk_id": "doc_test_2_c1",
            }
        ],
        experts=[
            {
                "name": "Sean Gallagher",
                "roles": ["Document Owner"],
                "evidence": [
                    {
                        "doc_id": "doc_test_3",
                        "role": "Document Owner",
                        "document_title": "Runbook Test",
                    }
                ],
            }
        ],
        available=True,
    )

    summary = expand_knowledge_graph(
        entities_parquet_path=test_settings.entities_parquet_path,
        kg_store=kg_store,
        domain_catalog=mock_catalog,
        min_frequency=2,
    )

    assert summary.status == "available"
    assert summary.total_raw_mentions == 25553
    # 8690 TIME rows must be filtered out
    assert summary.temporal_noise_filtered == 8690
    assert summary.generic_noise_filtered > 4000
    assert summary.expanded_entities_count > 1000
    assert summary.curated_overlap_count >= 5

    # Verify relationships were extracted
    assert summary.decision_relationships_count > 0
    assert summary.risk_relationships_count > 0
    assert summary.expert_relationships_count > 0
    assert summary.total_expanded_relationships > 0

    # Verify KnowledgeGraphStore received the expanded graph
    assert len(kg_store._expanded_entities) == summary.expanded_entities_count
    assert len(kg_store._expanded_relationships) == summary.total_expanded_relationships


def test_backward_compatibility_include_expanded_toggle(test_settings: Settings):
    """Verify include_expanded=False returns only curated graph while True includes expansion."""
    kg_store = KnowledgeGraphStore.from_config(
        entities_csv=test_settings.graph_entities_csv,
        relationships_csv=test_settings.graph_relationships_csv,
        neo4j_configured=False,
    )

    # Attach small mock expansion
    mock_expanded_ent = [
        {
            "entity_id": "EXP_E0001",
            "canonical_name": "Kubernetes Cluster",
            "surface_form": "Kubernetes Cluster",
            "entity_type": "TECHNOLOGY",
            "validation_status": "EXPANDED",
            "tier": "expanded",
            "confidence": "HIGH",
        }
    ]
    mock_expanded_rel = [
        {
            "relationship_id": "EXP_R0001",
            "source_entity_id": "EXP_E0001",
            "source": "Kubernetes Cluster",
            "relationship": "USES",
            "target_entity_id": "E001",
            "target": "Redwood",
            "validation_status": "EXPANDED",
            "tier": "expanded",
            "confidence": "HIGH",
        }
    ]
    kg_store.attach_expanded_graph(
        expanded_entities=mock_expanded_ent,
        expanded_relationships=mock_expanded_rel,
        summary={"status": "available", "expanded_entities_count": 1},
    )

    # 1. Default (include_expanded=False): ONLY curated entities
    curated_ents, _ = kg_store.list_entities(include_expanded=False, limit=100)
    assert not any(e["entity_id"] == "EXP_E0001" for e in curated_ents)
    assert not any(e.get("tier") == "expanded" for e in curated_ents)

    # 2. Expanded (include_expanded=True): includes EXP_E0001
    all_ents, _ = kg_store.list_entities(include_expanded=True, limit=100)
    assert any(e["entity_id"] == "EXP_E0001" for e in all_ents)
    exp_item = next(e for e in all_ents if e["entity_id"] == "EXP_E0001")
    assert exp_item["tier"] == "expanded"
    assert exp_item["provenance"] == "expanded_corpus"

    # 3. Default relationships: ONLY curated relationships
    curated_rels, _ = kg_store.search_relationships(include_expanded=False, top_k=100)
    assert not any(r["relationship_id"] == "EXP_R0001" for r in curated_rels)

    # 4. Expanded relationships: includes EXP_R0001
    all_rels, _ = kg_store.search_relationships(include_expanded=True, top_k=100)
    assert any(r["relationship_id"] == "EXP_R0001" for r in all_rels)


def test_graph_api_endpoints_with_expansion(auth_client_and_user):
    """Test API endpoints /graph/entities, /graph/relationships, /graph/overview, /graph/expansion/summary."""
    client, user_id, company_id = auth_client_and_user

    # 1. Test /graph/expansion/summary
    res_summary = client.get("/graph/expansion/summary")
    assert res_summary.status_code == 200
    data_summary = res_summary.json()
    assert data_summary["status"] == "available"
    assert data_summary["total_raw_mentions"] == 25553
    assert data_summary["expanded_entities_count"] > 1000

    # 2. Test /graph/entities default vs expanded
    res_default = client.get("/graph/entities?limit=100")
    assert res_default.status_code == 200
    default_ents = res_default.json()["entities"]
    assert not any(e.get("tier") == "expanded" for e in default_ents)

    res_exp = client.get("/graph/entities?include_expanded=true&limit=100")
    assert res_exp.status_code == 200
    exp_ents = res_exp.json()["entities"]
    assert any(e.get("tier") == "expanded" for e in exp_ents)

    # 3. Test /graph/relationships default vs expanded
    res_rel_default = client.get("/graph/relationships?limit=100")
    assert res_rel_default.status_code == 200
    assert not any(r.get("tier") == "expanded" for r in res_rel_default.json()["relationships"])

    res_rel_exp = client.get("/graph/relationships?include_expanded=true&limit=100")
    assert res_rel_exp.status_code == 200
    assert any(r.get("tier") == "expanded" for r in res_rel_exp.json()["relationships"])

    # 4. Test /graph/overview
    res_ov_default = client.get("/graph/overview")
    assert res_ov_default.status_code == 200
    ov_default = res_ov_default.json()
    assert ov_default["expanded_entities"] == 0

    res_ov_exp = client.get("/graph/overview?include_expanded=true")
    assert res_ov_exp.status_code == 200
    ov_exp = res_ov_exp.json()
    assert ov_exp["expanded_entities"] > 1000
    assert ov_exp["expanded_relationships"] > 0


def test_tenant_isolation_on_expansion_endpoints(auth_client_and_user):
    """Verify cross-company tenant isolation is enforced on expansion endpoints."""
    client, user_id, company_id = auth_client_and_user
    wrong_company_id = company_id + 999

    res = client.get(f"/graph/expansion/summary?company_id={wrong_company_id}")
    assert res.status_code == 403

    res2 = client.get(
        "/graph/expansion/summary",
        headers={"X-Company-ID": str(wrong_company_id)},
    )
    assert res2.status_code == 403
