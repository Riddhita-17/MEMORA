"""Enterprise document lifecycle service: upload, versioning, indexing, and deletion."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import uuid
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Document, DocumentAuditLog, DocumentChunk, User
from app.rag.cache import get_rag_cache
from app.retrieval.registry import RetrievalRegistry
from app.services.document_parser import (
    chunk_document_text,
    compute_sha256,
    validate_and_extract_text,
)
from app.services.kg_extractor import extract_relationships_from_chunk

logger = logging.getLogger(__name__)


def serialize_document_summary(doc: Document) -> dict[str, Any]:
    """Serialize a Document database record for API responses."""
    return {
        "id": doc.id,
        "doc_id": doc.doc_id,
        "company_id": doc.company_id,
        "filename": doc.filename,
        "title": doc.title,
        "content_type": doc.content_type,
        "file_size": doc.file_size,
        "sha256_hash": doc.sha256_hash,
        "version": doc.version,
        "parent_doc_id": doc.parent_doc_id,
        "is_latest": doc.is_latest,
        "status": doc.status,
        "status_message": doc.status_message,
        "char_count": doc.char_count,
        "word_count": doc.word_count,
        "chunk_count": doc.chunk_count,
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
        "deleted_at": doc.deleted_at.isoformat() if doc.deleted_at else None,
    }


def upload_and_process_document(
    db: Session,
    *,
    user: User,
    filename: str,
    file_bytes: bytes,
    title: str | None = None,
    replaces_doc_id: str | None = None,
    retrieval_registry: RetrievalRegistry | None = None,
) -> dict[str, Any]:
    """
    Validate, version, chunk, embed, index, and extract KG facts from an uploaded document.
    """
    settings = get_settings()

    # 1. Validate file format, magic bytes, and extract clean text
    safe_name, mime_type, extracted_text = validate_and_extract_text(
        filename=filename,
        content=file_bytes,
    )
    doc_title = title.strip() if title and title.strip() else safe_name
    file_sha256 = compute_sha256(file_bytes)

    # 2. Check for duplicate upload in the same company
    existing_duplicate = (
        db.query(Document)
        .filter(
            Document.company_id == user.company_id,
            Document.sha256_hash == file_sha256,
            Document.status != "deleted",
        )
        .first()
    )
    if existing_duplicate:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Duplicate document detected: an identical file is already indexed as "
                f"'{existing_duplicate.filename}' (version {existing_duplicate.version}, "
                f"ID: {existing_duplicate.doc_id})."
            ),
        )

    # 3. Determine versioning hierarchy
    version = 1
    parent_doc_id = None
    if replaces_doc_id:
        target_doc = (
            db.query(Document)
            .filter(
                Document.company_id == user.company_id,
                Document.doc_id == replaces_doc_id,
                Document.status != "deleted",
            )
            .first()
        )
        if not target_doc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Target document to replace '{replaces_doc_id}' not found in your company.",
            )
        version = target_doc.version + 1
        parent_doc_id = target_doc.parent_doc_id or target_doc.doc_id
        # Mark target document as no longer latest
        target_doc.is_latest = False
        # Deactivate previous version's chunks so they aren't cited
        db.query(DocumentChunk).filter(DocumentChunk.doc_id == target_doc.doc_id).update(
            {"is_active": False}
        )
        if retrieval_registry is not None:
            retrieval_registry.deactivate_document(target_doc.doc_id)
    else:
        # Check if an active document with the identical filename exists in the company
        prev_doc = (
            db.query(Document)
            .filter(
                Document.company_id == user.company_id,
                Document.filename == safe_name,
                Document.status != "deleted",
                Document.is_latest.is_(True),
            )
            .first()
        )
        if prev_doc:
            version = prev_doc.version + 1
            parent_doc_id = prev_doc.parent_doc_id or prev_doc.doc_id
            prev_doc.is_latest = False
            db.query(DocumentChunk).filter(DocumentChunk.doc_id == prev_doc.doc_id).update(
                {"is_active": False}
            )
            if retrieval_registry is not None:
                retrieval_registry.deactivate_document(prev_doc.doc_id)

    # 4. Generate persistent doc_id and save raw file to isolated disk storage
    doc_id = f"doc_{uuid.uuid4().hex[:16]}"
    upload_dir = settings.instance_dir / "uploads" / f"company_{user.company_id}"
    upload_dir.mkdir(parents=True, exist_ok=True)
    file_disk_path = upload_dir / f"{doc_id}_{safe_name}"
    file_disk_path.write_bytes(file_bytes)

    # 5. Create Document record in SQLite
    doc_record = Document(
        doc_id=doc_id,
        company_id=user.company_id,
        uploaded_by_user_id=user.id,
        filename=safe_name,
        title=doc_title,
        content_type=mime_type,
        file_size=len(file_bytes),
        sha256_hash=file_sha256,
        version=version,
        parent_doc_id=parent_doc_id,
        is_latest=True,
        status="processing",
        storage_path=str(file_disk_path),
        char_count=len(extracted_text),
        word_count=len(extracted_text.split()),
        chunk_count=0,
    )
    db.add(doc_record)
    db.commit()
    db.refresh(doc_record)

    # 6. Chunk text
    raw_chunks = chunk_document_text(
        extracted_text,
        doc_id=doc_id,
        company_id=user.company_id,
        title=doc_title,
    )

    chunk_models: list[DocumentChunk] = []
    for rc in raw_chunks:
        c_model = DocumentChunk(
            chunk_id=rc["chunk_id"],
            doc_id=doc_id,
            company_id=user.company_id,
            chunk_index=rc["chunk_index"],
            content=rc["content"],
            char_count=rc["char_count"],
            word_count=rc["word_count"],
            is_active=True,
        )
        chunk_models.append(c_model)
        db.add(c_model)

    doc_record.chunk_count = len(chunk_models)
    db.commit()

    # 7. Extract Knowledge Graph entities & relationships
    extracted_rels: list[dict[str, Any]] = []
    extracted_ents: list[dict[str, Any]] = []
    for rc in raw_chunks:
        rels, ents = extract_relationships_from_chunk(
            rc["content"],
            doc_id=doc_id,
            chunk_id=rc["chunk_id"],
            doc_title=doc_title,
        )
        extracted_rels.extend(rels)
        extracted_ents.extend(ents)

    # 8. Dynamically index into RetrievalRegistry (FAISS, BM25, KG)
    if retrieval_registry is not None:
        try:
            retrieval_registry.add_document_chunks(
                doc_id=doc_id,
                company_id=user.company_id,
                title=doc_title,
                chunks=raw_chunks,
            )
            if extracted_rels or extracted_ents:
                retrieval_registry.kg_store.add_document_relationships(
                    doc_id=doc_id,
                    relationships=extracted_rels,
                    entities=extracted_ents,
                    company_id=user.company_id,
                )
            doc_record.status = "indexed"
            doc_record.status_message = (
                f"Successfully indexed {len(raw_chunks)} chunks and {len(extracted_rels)} KG facts."
            )
        except Exception as exc:
            logger.exception("Indexing failed for doc_id=%s", doc_id)
            doc_record.status = "failed"
            doc_record.status_message = f"Indexing failed: {exc}"
    else:
        doc_record.status = "indexed"
        doc_record.status_message = f"Saved {len(raw_chunks)} chunks (retrieval offline)."

    # 9. Record Audit Log
    audit_entry = DocumentAuditLog(
        company_id=user.company_id,
        doc_id=doc_id,
        user_id=user.id,
        action="upload" if version == 1 else "new_version",
        details=json.dumps(
            {
                "filename": safe_name,
                "version": version,
                "chunks": len(raw_chunks),
                "kg_facts": len(extracted_rels),
            }
        ),
    )
    db.add(audit_entry)
    db.commit()
    db.refresh(doc_record)

    # 10. Invalidate company RAG answer cache
    cache = get_rag_cache()
    cache.invalidate_company(user.company_id)
    logger.info("Indexed document %s for company_id=%s", doc_id, user.company_id)

    return {
        "success": True,
        "message": f"Document '{safe_name}' uploaded and indexed successfully.",
        "document": serialize_document_summary(doc_record),
        "chunks_indexed": len(raw_chunks),
        "kg_facts_extracted": len(extracted_rels),
    }


def list_company_documents(
    db: Session,
    *,
    company_id: int,
    search: str | None = None,
    status_filter: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List paginated documents belonging strictly to the user's company."""
    query = db.query(Document).filter(
        Document.company_id == company_id,
        Document.status != "deleted",
    )

    if status_filter and status_filter.strip():
        query = query.filter(Document.status == status_filter.strip().lower())

    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(
            (Document.filename.ilike(term)) | (Document.title.ilike(term))
        )

    total_count = query.count()
    docs = (
        query.order_by(desc(Document.created_at))
        .offset(max(0, offset))
        .limit(min(max(1, limit), 200))
        .all()
    )

    return {
        "total": total_count,
        "limit": limit,
        "offset": offset,
        "documents": [serialize_document_summary(d) for d in docs],
    }


def get_document_details(
    db: Session,
    *,
    company_id: int,
    doc_id: str,
) -> dict[str, Any]:
    """Retrieve metadata, version history, and chunk previews for a document."""
    doc = (
        db.query(Document)
        .filter(
            Document.company_id == company_id,
            Document.doc_id == doc_id,
        )
        .first()
    )
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found or does not belong to your company.",
        )

    # Version history: find all documents sharing the same root parent_doc_id or doc_id
    root_id = doc.parent_doc_id or doc.doc_id
    versions = (
        db.query(Document)
        .filter(
            Document.company_id == company_id,
            (Document.doc_id == root_id) | (Document.parent_doc_id == root_id),
        )
        .order_by(Document.version.asc())
        .all()
    )

    # Chunks preview
    chunks = (
        db.query(DocumentChunk)
        .filter(
            DocumentChunk.company_id == company_id,
            DocumentChunk.doc_id == doc_id,
        )
        .order_by(DocumentChunk.chunk_index.asc())
        .limit(20)
        .all()
    )

    return {
        "document": serialize_document_summary(doc),
        "versions": [serialize_document_summary(v) for v in versions],
        "chunks": [
            {
                "chunk_id": c.chunk_id,
                "chunk_index": c.chunk_index,
                "content_preview": c.content[:240] + ("..." if len(c.content) > 240 else ""),
                "char_count": c.char_count,
                "word_count": c.word_count,
                "is_active": c.is_active,
            }
            for c in chunks
        ],
    }


def delete_company_document(
    db: Session,
    *,
    user: User,
    doc_id: str,
    retrieval_registry: RetrievalRegistry | None = None,
) -> dict[str, Any]:
    """
    Safely delete a document, deactivating its chunks and pruning its KG provenance.
    """
    doc = (
        db.query(Document)
        .filter(
            Document.company_id == user.company_id,
            Document.doc_id == doc_id,
            Document.status != "deleted",
        )
        .first()
    )
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found or already deleted.",
        )

    # 1. Soft-delete document
    doc.status = "deleted"
    doc.is_latest = False
    doc.deleted_at = func.now()

    # 2. Deactivate all chunks for this doc in database scoped to user's company
    deactivated_chunks = (
        db.query(DocumentChunk)
        .filter(
            DocumentChunk.company_id == user.company_id,
            DocumentChunk.doc_id == doc_id,
        )
        .update({"is_active": False})
    )

    # 3. Prune from in-memory retrieval (FAISS, BM25, KG)
    if retrieval_registry is not None:
        retrieval_registry.deactivate_document(doc_id, company_id=user.company_id)

    # 4. Audit log entry
    audit = DocumentAuditLog(
        company_id=user.company_id,
        doc_id=doc_id,
        user_id=user.id,
        action="delete",
        details=json.dumps({"filename": doc.filename, "chunks_deactivated": deactivated_chunks}),
    )
    db.add(audit)
    db.commit()

    # 5. Invalidate RAG answer cache
    cache = get_rag_cache()
    cache.invalidate_company(user.company_id)
    logger.info("Deleted document %s for company_id=%s", doc_id, user.company_id)

    return {
        "success": True,
        "message": f"Document '{doc.filename}' deleted successfully.",
        "doc_id": doc_id,
        "chunks_deactivated": deactivated_chunks,
    }


def get_document_file_path(
    db: Session,
    *,
    company_id: int,
    doc_id: str,
) -> tuple[Path, str, str]:
    """Return verified path on disk, filename, and content_type for downloading."""
    doc = (
        db.query(Document)
        .filter(
            Document.company_id == company_id,
            Document.doc_id == doc_id,
            Document.status != "deleted",
        )
        .first()
    )
    if not doc or not doc.storage_path:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document file not found.",
        )

    file_path = Path(doc.storage_path)
    settings = get_settings()
    expected_company_dir = (settings.instance_dir / "uploads" / f"company_{company_id}").resolve()
    resolved_path = file_path.resolve()
    try:
        if not resolved_path.is_relative_to(expected_company_dir):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: document storage path outside authorized company workspace.",
            )
    except AttributeError:
        if not str(resolved_path).startswith(str(expected_company_dir)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: document storage path outside authorized company workspace.",
            )

    if not file_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stored document file is missing from disk.",
        )

    return file_path, doc.filename, doc.content_type
