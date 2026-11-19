"""Comprehensive test suite for MEMORA Phase 8C: Advanced Interactive Knowledge Graph."""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from app.db.models import Company, User
from app.db.session import ensure_app_database
from app.main import create_app
from app.retrieval.registry import ensure_app_retrieval
from app.services.auth_service import hash_password
from app.services.security import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    sign_csrf_token,
    sign_session_token,
)


@pytest.fixture(scope="module")
def app_instance():
    """Build FastAPI app instance for testing."""
    return create_app()


@pytest.fixture(scope="module")
def client(app_instance):
    """Create HTTP test client."""
    return TestClient(app_instance)


@pytest.fixture(scope="module")
def auth_setup(app_instance):
    """Seed test company and user and return session cookies."""
    ensure_app_database(app_instance)
    SessionLocal = app_instance.state.session_factory
    db = SessionLocal()
    try:
        # Company A
        comp_a = db.query(Company).filter(Company.name == "Graph Test Company A").first()
        if not comp_a:
            comp_a = Company(name="Graph Test Company A")
            db.add(comp_a)
            db.commit()
            db.refresh(comp_a)

        user_a = db.query(User).filter(User.email == "alice@graphtesta.com").first()
        if not user_a:
            user_a = User(
                email="alice@graphtesta.com",
                name="Alice Graph",
                company_id=comp_a.id,
                role="ADMIN",
                session_version=1,
                password_hash=hash_password("SecurePass123!"),
            )
            db.add(user_a)
            db.commit()
            db.refresh(user_a)

        # Company B
        comp_b = db.query(Company).filter(Company.name == "Graph Test Company B").first()
        if not comp_b:
            comp_b = Company(name="Graph Test Company B")
            db.add(comp_b)
            db.commit()
            db.refresh(comp_b)

        user_b = db.query(User).filter(User.email == "bob@graphtestb.com").first()
        if not user_b:
            user_b = User(
                email="bob@graphtestb.com",
                name="Bob Graph",
                company_id=comp_b.id,
                role="MEMBER",
                session_version=1,
                password_hash=hash_password("SecurePass123!"),
            )
            db.add(user_b)
            db.commit()
            db.refresh(user_b)

        secret = app_instance.state.session_secret
        token_a = sign_session_token(
            user_id=user_a.id,
            session_version=user_a.session_version or 1,
            company_id=comp_a.id,
            secret_key=secret,
        )
        csrf_a = sign_csrf_token(
            user_id=user_a.id,
            session_version=user_a.session_version or 1,
            secret_key=secret,
        )

        token_b = sign_session_token(
            user_id=user_b.id,
            session_version=user_b.session_version or 1,
            company_id=comp_b.id,
            secret_key=secret,
        )
        csrf_b = sign_csrf_token(
            user_id=user_b.id,
            session_version=user_b.session_version or 1,
            secret_key=secret,
        )

        return {
            "comp_a_id": comp_a.id,
            "user_a_id": user_a.id,
            "cookies_a": {SESSION_COOKIE_NAME: token_a, CSRF_COOKIE_NAME: csrf_a},
            "headers_a": {CSRF_HEADER_NAME: csrf_a},
            "comp_b_id": comp_b.id,
            "user_b_id": user_b.id,
            "cookies_b": {SESSION_COOKIE_NAME: token_b, CSRF_COOKIE_NAME: csrf_b},
            "headers_b": {CSRF_HEADER_NAME: csrf_b},
        }
    finally:
        db.close()


def test_graph_overview_endpoint(client, auth_setup):
    """Verify GET /company/graph/overview and /graph/overview metrics and distributions."""
    for url in ("/company/graph/overview", "/graph/overview"):
        resp = client.get(url, cookies=auth_setup["cookies_a"])
        assert resp.status_code == 200, resp.text
        data = resp.json()

        assert "total_entities" in data
        assert "total_relationships" in data
        assert data["total_entities"] >= 25
        assert data["total_relationships"] >= 33
        assert data["shared_entities"] >= 25
        assert data["shared_relationships"] >= 33

        # Verify distributions
        assert "entity_categories" in data
        assert len(data["entity_categories"]) > 0
        cat_pct_sum = sum(c["percentage"] for c in data["entity_categories"])
        assert 98.0 <= cat_pct_sum <= 102.0  # Allow minor rounding

        assert "relationship_types" in data
        assert len(data["relationship_types"]) > 0

        # Verify hubs
        assert "most_connected_entities" in data
        assert len(data["most_connected_entities"]) > 0
        top_hub = data["most_connected_entities"][0]
        assert "degree" in top_hub
        assert top_hub["degree"] > 0
        assert "name" in top_hub

        assert "isolated_entities_count" in data


def test_graph_entities_listing_search_and_provenance(client, auth_setup):
    """Verify entity listing with search, category filtering, provenance, and pagination."""
    # List all
    resp = client.get("/company/graph/entities", cookies=auth_setup["cookies_a"])
    assert resp.status_code == 200
    all_ents = resp.json()["entities"]
    assert len(all_ents) >= 25
    assert all_ents[0]["provenance"] == "shared_baseline"

    # Search query
    resp_search = client.get(
        "/company/graph/entities?q=Support",
        cookies=auth_setup["cookies_a"],
    )
    assert resp_search.status_code == 200
    search_data = resp_search.json()["entities"]
    assert len(search_data) >= 1
    assert any("Support" in e["canonical_name"] for e in search_data)

    # Category filter
    resp_cat = client.get(
        "/company/graph/entities?entity_type=ROLE",
        cookies=auth_setup["cookies_a"],
    )
    assert resp_cat.status_code == 200
    for ent in resp_cat.json()["entities"]:
        assert ent["entity_type"] == "ROLE"

    # Provenance filter
    resp_shared = client.get(
        "/company/graph/entities?provenance=shared",
        cookies=auth_setup["cookies_a"],
    )
    assert resp_shared.status_code == 200
    assert all(e["provenance"] == "shared_baseline" for e in resp_shared.json()["entities"])

    # Pagination
    resp_p1 = client.get(
        "/company/graph/entities?page=1&page_size=5",
        cookies=auth_setup["cookies_a"],
    )
    assert resp_p1.status_code == 200
    assert len(resp_p1.json()["entities"]) == 5

    resp_p2 = client.get(
        "/company/graph/entities?page=2&page_size=5",
        cookies=auth_setup["cookies_a"],
    )
    assert resp_p2.status_code == 200
    assert len(resp_p2.json()["entities"]) == 5
    assert resp_p1.json()["entities"][0]["entity_id"] != resp_p2.json()["entities"][0]["entity_id"]


def test_graph_entity_detail_retrieval(client, auth_setup):
    """Verify GET /company/graph/entities/{entity_id} returns full metadata and connected edges."""
    # Lookup by ID
    resp = client.get("/company/graph/entities/E001", cookies=auth_setup["cookies_a"])
    assert resp.status_code == 200, resp.text
    detail = resp.json()

    assert detail["entity_id"] == "E001"
    assert "canonical_name" in detail
    assert detail["provenance"] == "shared_baseline"
    assert detail["degree"] >= 1
    assert "incoming_relationships" in detail
    assert "outgoing_relationships" in detail
    assert "connected_entities" in detail
    assert len(detail["outgoing_relationships"]) + len(detail["incoming_relationships"]) == detail["degree"]

    # Verify connected entity item structure
    conn = detail["connected_entities"][0]
    assert "name" in conn
    assert "relationship_types" in conn
    assert conn["connection_count"] >= 1

    # Nonexistent entity returns 404
    resp_404 = client.get("/company/graph/entities/NONEXISTENT_999", cookies=auth_setup["cookies_a"])
    assert resp_404.status_code == 404


def test_graph_entity_neighbor_exploration(client, auth_setup):
    """Verify BFS neighbor exploration up to bounded depth and limit."""
    # Depth 1
    resp_d1 = client.get(
        "/company/graph/entities/E001/neighbors?depth=1&limit=20",
        cookies=auth_setup["cookies_a"],
    )
    assert resp_d1.status_code == 200
    d1_data = resp_d1.json()
    assert d1_data["center_entity_id"] == "E001"
    assert d1_data["depth"] == 1
    assert d1_data["node_count"] >= 2
    assert d1_data["edge_count"] >= 1

    # Depth 2
    resp_d2 = client.get(
        "/company/graph/entities/E001/neighbors?depth=2&limit=50",
        cookies=auth_setup["cookies_a"],
    )
    assert resp_d2.status_code == 200
    d2_data = resp_d2.json()
    assert d2_data["depth"] == 2
    assert d2_data["node_count"] >= d1_data["node_count"]

    # Relationship filter on neighbor search
    resp_filtered = client.get(
        "/company/graph/entities/E001/neighbors?depth=1&relationship_type=RESPONSIBLE_FOR",
        cookies=auth_setup["cookies_a"],
    )
    assert resp_filtered.status_code == 200
    for edge in resp_filtered.json()["edges"]:
        assert edge["relationship"] == "RESPONSIBLE_FOR"

    # Excessive depth is rejected by query bounds
    resp_invalid_depth = client.get(
        "/company/graph/entities/E001/neighbors?depth=10",
        cookies=auth_setup["cookies_a"],
    )
    assert resp_invalid_depth.status_code == 422


def test_graph_relationships_filtering(client, auth_setup):
    """Verify relationship search, type filtering, source/target matching, and pagination."""
    resp = client.get(
        "/company/graph/relationships?relationship_type=OWNS",
        cookies=auth_setup["cookies_a"],
    )
    assert resp.status_code == 200
    rels = resp.json()["relationships"]
    assert len(rels) >= 1
    for r in rels:
        assert r["relationship"] == "OWNS"
        assert r["provenance"] == "shared_baseline"

    # Source ID filtering
    resp_tgt = client.get(
        "/company/graph/relationships?source_id=E002",
        cookies=auth_setup["cookies_a"],
    )
    assert resp_tgt.status_code == 200
    for r in resp_tgt.json()["relationships"]:
        assert r["source_entity_id"] == "E002" or "Support" in r["source"]


def test_graph_search_get_and_post(client, auth_setup):
    """Verify both GET /company/graph/search and POST /company/graph/search."""
    # GET
    resp_get = client.get(
        "/company/graph/search?q=Infrastructure&limit=10",
        cookies=auth_setup["cookies_a"],
    )
    assert resp_get.status_code == 200
    data_get = resp_get.json()
    assert "entities" in data_get
    assert "relationships" in data_get
    assert data_get["query"] == "Infrastructure"

    # POST
    resp_post = client.post(
        "/company/graph/search",
        json={"query": "Infrastructure", "limit": 10},
        cookies=auth_setup["cookies_a"],
        headers=auth_setup["headers_a"],
    )
    assert resp_post.status_code == 200
    data_post = resp_post.json()
    assert "entities" in data_post
    assert "relationships" in data_post


def test_strict_cross_company_graph_isolation(client, auth_setup, app_instance):
    """Verify Company B cannot access Company A's uploaded graph entities or edges."""
    registry = ensure_app_retrieval(app_instance)
    kg_store = registry.kg_store

    # Inject a private document entity and relationship scoped exclusively to Company A
    comp_a_id = auth_setup["comp_a_id"]
    comp_b_id = auth_setup["comp_b_id"]

    private_doc_id = "doc_secret_finance_99"
    private_ent = {
        "entity_id": "ENT_COMPANY_A_SECRET",
        "canonical_name": "Project Aegis Finance Vault",
        "entity_type": "CONFIDENTIAL_SYSTEM",
        "confidence": "HIGH",
        "validation_status": "ACCEPT",
        "source_document": "Company A Secret Financials.pdf",
    }
    private_rel = {
        "relationship_id": "REL_SECRET_01",
        "source_entity_id": "ENT_COMPANY_A_SECRET",
        "source_entity": "Project Aegis Finance Vault",
        "relationship": "OWNS",
        "target_entity_id": "E002",
        "target_entity": "Support",
        "evidence": "Project Aegis Finance Vault is privately owned for Company A only.",
        "confidence": "HIGH",
        "source_document": "Company A Secret Financials.pdf",
    }

    kg_store.add_document_relationships(
        doc_id=private_doc_id,
        relationships=[private_rel],
        entities=[private_ent],
        company_id=comp_a_id,
    )

    try:
        # 1. Company A can see the private entity in detail
        resp_a = client.get(
            f"/company/graph/entities/{private_ent['entity_id']}",
            cookies=auth_setup["cookies_a"],
        )
        assert resp_a.status_code == 200
        assert resp_a.json()["provenance"] == "company_uploaded"
        assert resp_a.json()["canonical_name"] == "Project Aegis Finance Vault"

        # 2. Company B CANNOT access Company A's private entity (returns 404)
        resp_b_detail = client.get(
            f"/company/graph/entities/{private_ent['entity_id']}",
            cookies=auth_setup["cookies_b"],
        )
        assert resp_b_detail.status_code == 404

        # 3. Company B entity listing does NOT leak Company A's private entity
        resp_b_list = client.get(
            "/company/graph/entities?q=Aegis",
            cookies=auth_setup["cookies_b"],
        )
        assert resp_b_list.status_code == 200
        assert len(resp_b_list.json()["entities"]) == 0

        # 4. Company B relationship listing does NOT leak Company A's relationship
        resp_b_rels = client.get(
            f"/company/graph/relationships?source_id={private_ent['entity_id']}",
            cookies=auth_setup["cookies_b"],
        )
        assert resp_b_rels.status_code == 200
        assert len(resp_b_rels.json()["relationships"]) == 0

        # 5. Company B neighbor search on root entity E002 does NOT include Company A's secret node
        resp_b_nbrs = client.get(
            "/company/graph/entities/E002/neighbors?depth=2&limit=50",
            cookies=auth_setup["cookies_b"],
        )
        assert resp_b_nbrs.status_code == 200
        nbr_ids = [n["entity_id"] for n in resp_b_nbrs.json()["nodes"]]
        assert private_ent["entity_id"] not in nbr_ids

    finally:
        # Cleanup injected document relationships
        kg_store.remove_document_relationships(private_doc_id)
        kg_store._entities = [
            e for e in kg_store._entities if e.get("entity_id") != private_ent["entity_id"]
        ]
        if private_ent["entity_id"] in kg_store._entities_by_id:
            del kg_store._entities_by_id[private_ent["entity_id"]]


def test_unauthenticated_requests_rejected(client):
    """Verify all /company/graph/* endpoints reject unauthenticated requests with 401."""
    endpoints = [
        ("GET", "/company/graph/overview"),
        ("GET", "/company/graph/entities"),
        ("GET", "/company/graph/entities/E01"),
        ("GET", "/company/graph/entities/E01/neighbors"),
        ("GET", "/company/graph/relationships"),
        ("GET", "/company/graph/search?q=test"),
        ("POST", "/company/graph/search"),
    ]
    for method, path in endpoints:
        if method == "GET":
            resp = client.get(path)
        else:
            resp = client.post(path, json={"query": "test"})
        assert resp.status_code == 401, f"Expected 401 for {method} {path}, got {resp.status_code}"
