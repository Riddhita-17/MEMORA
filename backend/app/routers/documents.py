"""Company document lifecycle routes: upload, list, retrieve, and delete."""

from __future__ import annotations

from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.db.models import User
from app.db.session import get_db
from app.retrieval.registry import RetrievalRegistry, get_retrieval_registry
from app.services.auth_service import get_current_user
from app.services.document_service import (
    delete_company_document,
    get_document_details,
    get_document_file_path,
    list_company_documents,
    upload_and_process_document,
)

router = APIRouter(prefix="/company/documents", tags=["documents"])


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_document_endpoint(
    request: Request,
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    replaces_doc_id: str | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    retrieval: RetrievalRegistry = Depends(get_retrieval_registry),
) -> dict[str, Any]:
    """Upload, validate, chunk, embed, index, and extract KG facts from an enterprise document."""
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename cannot be empty.",
        )

    file_bytes = await file.read()
    return upload_and_process_document(
        db,
        user=current_user,
        filename=file.filename,
        file_bytes=file_bytes,
        title=title,
        replaces_doc_id=replaces_doc_id,
        retrieval_registry=retrieval,
    )


@router.get("")
def list_documents_endpoint(
    search: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List paginated documents belonging strictly to the authenticated user's company."""
    return list_company_documents(
        db,
        company_id=current_user.company_id,
        search=search,
        status_filter=status,
        limit=limit,
        offset=offset,
    )


@router.get("/{doc_id}")
def get_document_endpoint(
    doc_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retrieve metadata, version history, and chunk previews for a document."""
    return get_document_details(
        db,
        company_id=current_user.company_id,
        doc_id=doc_id,
    )


@router.delete("/{doc_id}")
def delete_document_endpoint(
    doc_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    retrieval: RetrievalRegistry = Depends(get_retrieval_registry),
) -> dict[str, Any]:
    """Safely delete a document, deactivating its chunks and invalidating caches."""
    return delete_company_document(
        db,
        user=current_user,
        doc_id=doc_id,
        retrieval_registry=retrieval,
    )


@router.get("/{doc_id}/download")
def download_document_endpoint(
    doc_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    """Safely download the stored document file with company authorization."""
    file_path, filename, content_type = get_document_file_path(
        db,
        company_id=current_user.company_id,
        doc_id=doc_id,
    )
    return FileResponse(
        path=file_path,
        filename=filename,
        media_type=content_type,
    )
