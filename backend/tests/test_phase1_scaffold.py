"""Verification tests for the Phase 1 unified scaffold and configuration."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import BACKEND_DIR, PROJECT_ROOT, get_settings, load_settings
from app.main import create_app


def test_paths_isolated_inside_memora_unified() -> None:
    """All resolved config paths must live inside memora_unified without touching originals."""
    settings = load_settings(env_path=Path("__nonexistent__.env"))
    assert PROJECT_ROOT.name == "memora_unified"
    assert BACKEND_DIR == PROJECT_ROOT / "backend"
    for path in (
        settings.chunks_path,
        settings.cleaned_docs_path,
        settings.graph_entities_csv,
        settings.graph_relationships_csv,
        settings.faiss_index_path,
        settings.faiss_mapping_path,
        settings.database_path,
    ):
        resolved = str(path.resolve())
        assert "memora_unified" in resolved
        assert "Riddhita KG memora" not in resolved
        assert "purvaja Memora" not in resolved


def test_required_data_and_model_assets_exist() -> None:
    """Canonical corpus, curated KG CSVs, and FAISS index files must be present."""
    settings = load_settings()
    assets = settings.asset_status()
    for key in (
        "chunks_parquet",
        "cleaned_documents_parquet",
        "raw_documents_parquet",
        "entities_parquet",
        "graph_entities_csv",
        "graph_relationships_csv",
        "faiss_index",
        "faiss_mapping",
        "embeddings_npy",
    ):
        assert assets[key] is True, f"Missing expected asset: {key}"


def test_fresh_sqlite_db_not_prematurely_populated(tmp_path: Path) -> None:
    """Fresh SQLite initialization starts empty and stays isolated from original databases."""
    import sqlite3

    from app.db.session import create_db_engine, init_db

    settings = load_settings(env_path=Path("__nonexistent__.env"))
    resolved_db = str(settings.database_path.resolve())
    assert "memora_unified" in resolved_db
    assert "Riddhita KG memora" not in resolved_db
    assert "purvaja Memora" not in resolved_db

    fresh_db = tmp_path / "fresh_memora_accounts.db"
    engine = create_db_engine(fresh_db)
    init_db(engine)
    engine.dispose()

    with sqlite3.connect(fresh_db) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "user" in tables
        assert "company" in tables
        assert conn.execute("SELECT COUNT(*) FROM user").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM company").fetchone()[0] == 0


def test_graceful_unconfigured_external_services(monkeypatch) -> None:
    """App boots and reports fallback strategies cleanly when secrets are absent/placeholders."""
    monkeypatch.setenv("NEO4J_PASSWORD", "change-me-neo4j-password")
    monkeypatch.setenv("GROQ_API_KEY", "change-me-groq-api-key")
    monkeypatch.setenv("MEMORA_SECRET_KEY", "")

    settings = load_settings(env_path=Path("__nonexistent__.env"))
    assert settings.neo4j_configured is False
    assert settings.groq_configured is False
    assert settings.session_secret_configured is False


def test_fastapi_root_health_and_cors(monkeypatch) -> None:
    """GET / and GET /health return 200 without leaking secrets, and CORS allows Vite."""
    monkeypatch.delenv("MEMORA_CORS_ORIGINS", raising=False)
    monkeypatch.setenv("NEO4J_PASSWORD", "super-secret-neo4j-pw")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_super_secret_token_value")
    monkeypatch.setenv("MEMORA_SECRET_KEY", "super-secret-signing-key")
    get_settings.cache_clear()

    try:
        settings = load_settings(env_path=Path("__nonexistent__.env"))
        client = TestClient(create_app(settings=settings))

        root_resp = client.get("/")
        assert root_resp.status_code == 200
        assert root_resp.json()["service"] == "MEMORA Unified API"

        for origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
            health_resp = client.get(
                "/health",
                headers={"Origin": origin},
            )
            assert health_resp.status_code == 200
            assert health_resp.headers.get("access-control-allow-origin") == origin

        payload = health_resp.json()
        assert payload["status"] == "ok"
        assert payload["required_assets_ready"] is True

        serialized = json.dumps(payload)
        assert "super-secret-neo4j-pw" not in serialized
        assert "gsk_super_secret_token_value" not in serialized
        assert "super-secret-signing-key" not in serialized
    finally:
        get_settings.cache_clear()


def test_missing_route_returns_frontend_compatible_error_field() -> None:
    """Ensure FastAPI 404 returns an 'error' field matching App.jsx expectations."""
    client = TestClient(create_app())
    resp = client.get("/nonexistent-endpoint")
    assert resp.status_code == 404
    assert "error" in resp.json()
