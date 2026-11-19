"""Tests for MEMORA Phase 8A: Enterprise Knowledge Management.

Verifies:
- Document upload (PDF, DOCX, TXT)
- File size, extension, and content magic-byte validation
- Authenticated, company-scoped operations
- Document listing, searching, and filtering
- Document versioning and duplicate detection via SHA-256
- Safe deletion, chunk deactivation, and cache invalidation
- Strict cross-company tenant isolation in storage and retrieval
"""

from __future__ import annotations

import dataclasses
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from starlette.testclient import TestClient

from app.config import Settings, load_settings
from app.db.models import Company, Document, DocumentAuditLog, DocumentChunk, User
from app.db.session import create_db_engine, init_db
from app.main import create_app
from app.rag.cache import get_rag_cache, reset_rag_cache
from app.retrieval.registry import RetrievalRegistry
from app.services.document_parser import (
    chunk_document_text,
    compute_sha256,
    sanitize_filename,
    validate_and_extract_text,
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
def test_app_and_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Set up isolated SQLite database, test companies, test users, and client."""
    db_path = tmp_path / "test_knowledge_mgmt.db"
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
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()

    # Seed 2 companies and users for tenant isolation testing
    comp1 = Company(id=1, name="Acme Corp")
    comp2 = Company(id=2, name="Beta Global")
    db.add_all([comp1, comp2])
    db.commit()

    user1 = User(
        id=1,
        name="Alice Admin",
        email="alice@acme.com",
        password_hash="mock_hash",
        role="admin",
        company_id=1,
        session_version=1,
        email_verified=True,
    )
    user2 = User(
        id=2,
        name="Bob Admin",
        email="bob@beta.com",
        password_hash="mock_hash",
        role="admin",
        company_id=2,
        session_version=1,
        email_verified=True,
    )
    db.add_all([user1, user2])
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

    reset_rag_cache()


def _auth_cookies_and_headers(user_id: int, company_id: int) -> tuple[dict[str, str], dict[str, str]]:
    """Generate authenticated session and CSRF headers."""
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


def test_sanitize_filename() -> None:
    """Verify filename sanitization prevents path traversal and dangerous characters."""
    assert sanitize_filename("../../../etc/passwd") == "passwd"
    assert sanitize_filename("..\\..\\windows\\system32\\cmd.exe") == "cmd.exe"
    assert sanitize_filename("Normal Report 2026.pdf") == "Normal Report 2026.pdf"
    assert sanitize_filename("file;rm -rf;.txt") == "file_rm -rf_.txt"


def test_validate_and_extract_text_plain() -> None:
    """Verify plain text and markdown extraction."""
    content = b"This is a test plain text document about Redwood private deployment."
    safe_name, mime, text = validate_and_extract_text("readme.txt", content)
    assert safe_name == "readme.txt"
    assert mime == "text/plain"
    assert "Redwood private deployment" in text


def test_validate_and_extract_text_security_rejections() -> None:
    """Verify forbidden extensions, empty files, and magic byte mismatch rejections."""
    # Empty file
    with pytest.raises(Exception) as exc:
        validate_and_extract_text("empty.txt", b"")
    assert "empty" in str(exc.value.detail).lower()

    # Forbidden extension
    with pytest.raises(Exception) as exc:
        validate_and_extract_text("malicious.exe", b"MZ\x90\x00...")
    assert "forbidden" in str(exc.value.detail).lower()

    # Fake PDF (text disguised as PDF)
    with pytest.raises(Exception) as exc:
        validate_and_extract_text("fake.pdf", b"This is not a PDF file")
    assert "magic header" in str(exc.value.detail).lower()


def test_chunk_document_text() -> None:
    """Verify chunk_document_text creates cohesive overlapping chunks with accurate metadata."""
    sample_text = (
        "Paragraph 1 discusses the architecture of the distributed gateway and ingress routes.\n\n"
        "Paragraph 2 outlines the operator procedure for maintenance windows and failover.\n\n"
        "Paragraph 3 covers rollback hooks and database migration rollback scripts."
    )
    chunks = chunk_document_text(
        sample_text,
        doc_id="doc_12345",
        company_id=1,
        title="Architecture Guide",
        target_words=10,
        overlap_words=2,
    )
    assert len(chunks) >= 3
    for c in chunks:
        assert c["doc_id"] == "doc_12345"
        assert c["company_id"] == 1
        assert c["title"] == "Architecture Guide"
        assert c["word_count"] > 0
        assert c["char_count"] > 0


def test_document_upload_and_company_isolation(test_app_and_db) -> None:
    """Verify uploading a document for Company 1, listing, and verifying Company 2 cannot access it."""
    client = test_app_and_db["client"]
    c1_cookies, c1_headers = _auth_cookies_and_headers(user_id=1, company_id=1)
    c2_cookies, c2_headers = _auth_cookies_and_headers(user_id=2, company_id=2)

    # 1. Company 1 uploads a text document
    file_content = (
        b"Redwood Private Deployment Policy\n\n"
        b"Solution Engineer is responsible for ingress configuration. "
        b"Incident Commander owns production rollouts. "
        b"All changes must be reviewed by Customer Success."
    )
    res_upload = client.post(
        "/company/documents/upload",
        files={"file": ("redwood_policy.txt", io.BytesIO(file_content), "text/plain")},
        data={"title": "Redwood Private Deployment Policy"},
        cookies=c1_cookies,
        headers=c1_headers,
    )
    assert res_upload.status_code == 201
    upload_data = res_upload.json()
    assert upload_data["success"] is True
    doc = upload_data["document"]
    doc_id = doc["doc_id"]
    assert doc["company_id"] == 1
    assert doc["version"] == 1
    assert doc["is_latest"] is True
    assert doc["status"] == "indexed"
    assert upload_data["chunks_indexed"] >= 1

    # 2. Company 1 lists documents -> sees the uploaded document
    res_list_c1 = client.get("/company/documents", cookies=c1_cookies, headers=c1_headers)
    assert res_list_c1.status_code == 200
    list_data_c1 = res_list_c1.json()
    assert list_data_c1["total"] == 1
    assert list_data_c1["documents"][0]["doc_id"] == doc_id

    # 3. Company 2 lists documents -> sees ZERO documents (strict isolation!)
    res_list_c2 = client.get("/company/documents", cookies=c2_cookies, headers=c2_headers)
    assert res_list_c2.status_code == 200
    list_data_c2 = res_list_c2.json()
    assert list_data_c2["total"] == 0
    assert len(list_data_c2["documents"]) == 0

    # 4. Company 2 attempts to get Company 1's document details -> 404 Not Found
    res_get_c2 = client.get(f"/company/documents/{doc_id}", cookies=c2_cookies, headers=c2_headers)
    assert res_get_c2.status_code == 404

    # 5. Company 2 attempts to download Company 1's document -> 404 Not Found
    res_down_c2 = client.get(f"/company/documents/{doc_id}/download", cookies=c2_cookies, headers=c2_headers)
    assert res_down_c2.status_code == 404

    # 6. Company 1 downloads the document -> 200 OK with original content
    res_down_c1 = client.get(f"/company/documents/{doc_id}/download", cookies=c1_cookies, headers=c1_headers)
    assert res_down_c1.status_code == 200
    assert b"Redwood Private Deployment Policy" in res_down_c1.content


def test_duplicate_upload_detection(test_app_and_db) -> None:
    """Verify that uploading an identical file (same SHA-256) returns 409 Conflict."""
    client = test_app_and_db["client"]
    c1_cookies, c1_headers = _auth_cookies_and_headers(user_id=1, company_id=1)

    file_content = b"Enterprise Security Standard v1. All keys must be rotated annually."

    # First upload -> 201 Created
    res1 = client.post(
        "/company/documents/upload",
        files={"file": ("security_standard.txt", io.BytesIO(file_content), "text/plain")},
        cookies=c1_cookies,
        headers=c1_headers,
    )
    assert res1.status_code == 201

    # Second upload with identical content -> 409 Conflict
    res2 = client.post(
        "/company/documents/upload",
        files={"file": ("security_standard_duplicate.txt", io.BytesIO(file_content), "text/plain")},
        cookies=c1_cookies,
        headers=c1_headers,
    )
    assert res2.status_code == 409
    assert "Duplicate document detected" in res2.json()["detail"]


def test_document_versioning(test_app_and_db) -> None:
    """Verify version tracking and re-indexing when updating a document."""
    client = test_app_and_db["client"]
    c1_cookies, c1_headers = _auth_cookies_and_headers(user_id=1, company_id=1)

    v1_content = b"Service Level Agreement Version 1: Target availability is 99.9%."
    v2_content = b"Service Level Agreement Version 2: Target availability is 99.95%."

    # Upload Version 1
    res1 = client.post(
        "/company/documents/upload",
        files={"file": ("sla.txt", io.BytesIO(v1_content), "text/plain")},
        data={"title": "Service Level Agreement"},
        cookies=c1_cookies,
        headers=c1_headers,
    )
    assert res1.status_code == 201
    doc_v1 = res1.json()["document"]
    assert doc_v1["version"] == 1
    assert doc_v1["is_latest"] is True

    # Upload Version 2 referencing replaces_doc_id
    res2 = client.post(
        "/company/documents/upload",
        files={"file": ("sla.txt", io.BytesIO(v2_content), "text/plain")},
        data={"title": "Service Level Agreement", "replaces_doc_id": doc_v1["doc_id"]},
        cookies=c1_cookies,
        headers=c1_headers,
    )
    assert res2.status_code == 201
    doc_v2 = res2.json()["document"]
    assert doc_v2["version"] == 2
    assert doc_v2["is_latest"] is True
    assert doc_v2["parent_doc_id"] == doc_v1["doc_id"]

    # Verify version history endpoint returns both v1 and v2
    res_details = client.get(f"/company/documents/{doc_v2['doc_id']}", cookies=c1_cookies, headers=c1_headers)
    assert res_details.status_code == 200
    details = res_details.json()
    assert len(details["versions"]) == 2
    assert details["versions"][0]["version"] == 1
    assert details["versions"][0]["is_latest"] is False
    assert details["versions"][1]["version"] == 2
    assert details["versions"][1]["is_latest"] is True


def test_document_deletion_and_cache_invalidation(test_app_and_db) -> None:
    """Verify safe document deletion, chunk deactivation, and cache clearing."""
    client = test_app_and_db["client"]
    c1_cookies, c1_headers = _auth_cookies_and_headers(user_id=1, company_id=1)
    c2_cookies, c2_headers = _auth_cookies_and_headers(user_id=2, company_id=2)

    file_content = b"Incident escalation runbook. Primary contact: Oncall SRE."
    res_upload = client.post(
        "/company/documents/upload",
        files={"file": ("escalation.txt", io.BytesIO(file_content), "text/plain")},
        cookies=c1_cookies,
        headers=c1_headers,
    )
    doc_id = res_upload.json()["document"]["doc_id"]

    # Populate cache for company 1
    cache = get_rag_cache()
    cache.set(company_id=1, query="escalation", payload={"answer": "cached answer", "verified": True, "diagnostics": {}})
    assert cache.get(company_id=1, query="escalation") is not None

    # Company 2 tries to delete Company 1's document -> 404 Not Found
    res_del_c2 = client.delete(f"/company/documents/{doc_id}", cookies=c2_cookies, headers=c2_headers)
    assert res_del_c2.status_code == 404

    # Company 1 deletes document -> 200 OK
    res_del_c1 = client.delete(f"/company/documents/{doc_id}", cookies=c1_cookies, headers=c1_headers)
    assert res_del_c1.status_code == 200
    assert res_del_c1.json()["success"] is True

    # Document should now be excluded from active listing
    res_list = client.get("/company/documents", cookies=c1_cookies, headers=c1_headers)
    assert res_list.json()["total"] == 0

    # Cache should be invalidated for company 1
    assert cache.get(company_id=1, query="escalation") is None

    # Check database: Document marked deleted, chunks marked inactive
    SessionLocal = test_app_and_db["SessionLocal"]
    db = SessionLocal()
    doc_in_db = db.query(Document).filter(Document.doc_id == doc_id).first()
    assert doc_in_db.status == "deleted"
    assert doc_in_db.deleted_at is not None

    chunks_in_db = db.query(DocumentChunk).filter(DocumentChunk.doc_id == doc_id).all()
    assert all(c.is_active is False for c in chunks_in_db)

    # Audit log recorded
    audit = db.query(DocumentAuditLog).filter(DocumentAuditLog.doc_id == doc_id, DocumentAuditLog.action == "delete").first()
    assert audit is not None
    db.close()


def test_docx_parsing_support() -> None:
    """Verify DOCX binary parsing using python-docx."""
    from docx import Document as DocxDoc

    docx_stream = io.BytesIO()
    doc = DocxDoc()
    doc.add_heading("Operational Runbook", level=1)
    doc.add_paragraph("This is the main operational runbook content.")
    doc.save(docx_stream)
    docx_bytes = docx_stream.getvalue()

    safe_name, mime, text = validate_and_extract_text("runbook.docx", docx_bytes)
    assert safe_name == "runbook.docx"
    assert "wordprocessingml" in mime
    assert "Operational Runbook" in text
    assert "operational runbook content" in text


def test_unauthenticated_requests_rejected(test_app_and_db) -> None:
    """Verify all document routes reject unauthenticated requests."""
    client = test_app_and_db["client"]
    assert client.get("/company/documents").status_code == 401
    assert client.post("/company/documents/upload").status_code == 401
    assert client.get("/company/documents/doc_123").status_code == 401
    assert client.delete("/company/documents/doc_123").status_code == 401
    assert client.get("/company/documents/doc_123/download").status_code == 401
