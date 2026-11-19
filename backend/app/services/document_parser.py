"""Document parsing, text extraction, validation, and chunking service."""

from __future__ import annotations

import hashlib
import io
import logging
import re
from typing import Any

from fastapi import HTTPException, status

logger = logging.getLogger(__name__)

# Security & size limits
MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024  # 25 MB
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
FORBIDDEN_EXTENSIONS = {
    ".exe", ".dll", ".bat", ".cmd", ".sh", ".py", ".js", ".vbs",
    ".ps1", ".jar", ".msi", ".html", ".htm", ".svg", ".php", ".phtml"
}

# Supported MIME patterns
MIME_MAP = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
}


def compute_sha256(content: bytes) -> str:
    """Calculate hex SHA-256 digest of raw binary content."""
    hasher = hashlib.sha256()
    hasher.update(content)
    return hasher.hexdigest()


def sanitize_filename(filename: str) -> str:
    """Clean filename against path traversal attacks and shell injection."""
    base = filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].strip()
    cleaned = re.sub(r"[^a-zA-Z0-9_.\- ]+", "_", base)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned or cleaned.startswith("."):
        cleaned = f"document_{cleaned}"
    return cleaned[:180]


def _extract_text_from_pdf(content: bytes) -> str:
    """Extract clean text from PDF bytes using pypdf."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(content))
        pages_text: list[str] = []
        for idx, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            text = text.strip()
            if text:
                pages_text.append(text)
        extracted = "\n\n".join(pages_text).strip()
        if not extracted:
            raise ValueError(
                "PDF contains no extractable text. Scanned images or password-protected "
                "PDFs are not supported."
            )
        return extracted
    except Exception as exc:
        logger.warning("PDF extraction failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Failed to extract text from PDF: {exc}",
        ) from exc


def _extract_text_from_docx(content: bytes) -> str:
    """Extract clean text from DOCX bytes using python-docx or zipfile XML fallback."""
    try:
        from docx import Document

        doc = Document(io.BytesIO(content))
        paragraphs: list[str] = []
        for p in doc.paragraphs:
            text = p.text.strip()
            if text:
                paragraphs.append(text)
        for table in doc.tables:
            for row in table.rows:
                row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    paragraphs.append(row_text)
        extracted = "\n\n".join(paragraphs).strip()
        if not extracted:
            raise ValueError("DOCX document contains no text.")
        return extracted
    except Exception as exc:
        logger.warning("python-docx extraction failed (%s), attempting zipfile fallback", exc)
        try:
            import xml.etree.ElementTree as ET
            import zipfile

            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                xml_content = zf.read("word/document.xml")
            tree = ET.fromstring(xml_content)
            # Find all text nodes in w:t tags
            texts = [node.text for node in tree.iter() if node.tag.endswith("t") and node.text]
            extracted = " ".join(texts).strip()
            if not extracted:
                raise ValueError("DOCX document contains no text.")
            return extracted
        except Exception as inner_exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Failed to extract text from DOCX: {inner_exc}",
            ) from inner_exc


def _extract_text_from_plain(content: bytes) -> str:
    """Extract clean text from UTF-8/plain text bytes validating against binary disguise."""
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        try:
            text = content.decode("latin-1")
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Text file is not valid UTF-8 or Latin-1 text.",
            ) from exc

    # Binary disguise check: if non-printable characters exceed 2%, reject as binary
    non_printable = sum(1 for ch in text if ord(ch) < 32 and ch not in "\n\r\t\f\b")
    if len(text) > 0 and (non_printable / len(text)) > 0.02:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="File appears to be a binary file disguised as text.",
        )
    cleaned = text.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Uploaded text file is empty.",
        )
    return cleaned


def validate_and_extract_text(
    filename: str,
    content: bytes,
    declared_mime: str | None = None,
) -> tuple[str, str, str]:
    """
    Validate file content, check magic headers, and extract clean text.

    Returns:
        (sanitized_filename, normalized_mime_type, extracted_text)
    """
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty (0 bytes).",
        )

    if len(content) > MAX_FILE_SIZE_BYTES:
        max_mb = MAX_FILE_SIZE_BYTES // (1024 * 1024)
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum allowed size of {max_mb} MB.",
        )

    safe_name = sanitize_filename(filename)
    ext = "." + safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""

    if ext in FORBIDDEN_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File extension '{ext}' is forbidden for security reasons.",
        )

    if ext not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format '{ext}'. Allowed formats: {allowed}",
        )

    # Magic byte verification
    if ext == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="File content does not match standard PDF magic header (%PDF-).",
            )
        extracted_text = _extract_text_from_pdf(content)
        mime = MIME_MAP[ext]

    elif ext == ".docx":
        if not content.startswith(b"PK\x03\x04"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="File content does not match DOCX package header (PK..).",
            )
        extracted_text = _extract_text_from_docx(content)
        mime = MIME_MAP[ext]

    else:  # .txt or .md
        extracted_text = _extract_text_from_plain(content)
        mime = MIME_MAP.get(ext, "text/plain")

    return safe_name, mime, extracted_text


def chunk_document_text(
    text: str,
    *,
    doc_id: str,
    company_id: int,
    title: str,
    target_words: int = 220,
    overlap_words: int = 30,
) -> list[dict[str, Any]]:
    """
    Split extracted text into semantically cohesive overlapping chunks.

    Supports intelligent section boundary detection (numbered policy sections,
    markdown headings, and labeled clauses) so each distinct policy domain forms
    a focused, cohesive chunk without bleeding unrelated sections together.
    """
    if not text.strip():
        return []

    # Normalize newlines and whitespace
    normalized = re.sub(r"\r\n|\r", "\n", text)

    # Strip repetitive page headers/footers commonly found in extracted multi-page PDFs
    normalized = re.sub(
        r"(?i)\bMEMORA Demo Dataset \| Fictional sample document\s*Page \d+\s*",
        "",
        normalized,
    )

    # Detect section boundaries:
    # 1. Numbered sections: e.g. "1. Purpose", "2. Scope", "3. Information classification"
    # 2. Section/Article keywords: e.g. "Section 1", "Article 2", "Appendix A"
    # 3. Markdown headings: "# Heading", "## Subheading"
    # 4. Standard testing/disclaimer headers
    section_split_re = re.compile(
        r"\n(?=(?:[0-9]{1,2}\.\s+[A-Z]|Section\s+[0-9A-Z]|Article\s+[0-9A-Z]|#{1,4}\s+[A-Z]|Testing note:))"
    )
    segments = [s.strip() for s in section_split_re.split(normalized) if s.strip()]

    # Break segments further by double newlines if paragraphs exist inside a section
    paragraphs: list[str] = []
    for seg in segments:
        sub_paras = [p.strip() for p in seg.split("\n\n") if p.strip()]
        paragraphs.extend(sub_paras if sub_paras else [seg])

    # If document has few natural paragraphs, split by single newlines or sentence boundaries
    if len(paragraphs) <= 1 and len(text.split()) > target_words:
        paragraphs = [p.strip() for p in normalized.split("\n") if p.strip()]
    if len(paragraphs) <= 1 and len(text.split()) > target_words:
        sentences = re.split(r"(?<=[.!?])\s+", normalized)
        paragraphs = [s.strip() for s in sentences if s.strip()]

    chunks: list[dict[str, Any]] = []
    current_words: list[str] = []

    for para in paragraphs:
        para_words = para.split()
        if not para_words:
            continue

        # Check if this paragraph starts a new major structural section
        is_major_section = bool(
            re.match(
                r"^(?:[0-9]{1,2}\.\s+[A-Z]|Section\s+[0-9A-Z]|Article\s+[0-9A-Z]|#{1,4}\s+[A-Z]|Testing note:)",
                para,
            )
        )

        # If a new major section begins and we already have substantial accumulated content,
        # emit the current chunk so sections remain cleanly isolated.
        if is_major_section and len(current_words) >= 30:
            chunk_text = " ".join(current_words)
            chunk_index = len(chunks) + 1
            chunks.append(
                {
                    "chunk_id": f"{doc_id}_chunk_{chunk_index}",
                    "doc_id": doc_id,
                    "company_id": company_id,
                    "chunk_index": chunk_index,
                    "title": title,
                    "content": chunk_text,
                    "char_count": len(chunk_text),
                    "word_count": len(current_words),
                }
            )
            current_words = []

        if len(current_words) + len(para_words) <= target_words:
            current_words.extend(para_words)
        else:
            # Emit current chunk if it has enough words
            if current_words:
                chunk_text = " ".join(current_words)
                chunk_index = len(chunks) + 1
                chunks.append(
                    {
                        "chunk_id": f"{doc_id}_chunk_{chunk_index}",
                        "doc_id": doc_id,
                        "company_id": company_id,
                        "chunk_index": chunk_index,
                        "title": title,
                        "content": chunk_text,
                        "char_count": len(chunk_text),
                        "word_count": len(current_words),
                    }
                )
                # Keep overlap
                overlap = current_words[-overlap_words:] if len(current_words) > overlap_words else []
                current_words = list(overlap)

            # If single paragraph is larger than target_words, split it in windows
            while len(para_words) > target_words:
                slice_words = para_words[:target_words]
                chunk_index = len(chunks) + 1
                chunk_text = " ".join(slice_words)
                chunks.append(
                    {
                        "chunk_id": f"{doc_id}_chunk_{chunk_index}",
                        "doc_id": doc_id,
                        "company_id": company_id,
                        "chunk_index": chunk_index,
                        "title": title,
                        "content": chunk_text,
                        "char_count": len(chunk_text),
                        "word_count": len(slice_words),
                    }
                )
                para_words = para_words[target_words - overlap_words:]

            current_words.extend(para_words)

    # Emit tail chunk
    if current_words:
        chunk_text = " ".join(current_words)
        chunk_index = len(chunks) + 1
        chunks.append(
            {
                "chunk_id": f"{doc_id}_chunk_{chunk_index}",
                "doc_id": doc_id,
                "company_id": company_id,
                "chunk_index": chunk_index,
                "title": title,
                "content": chunk_text,
                "char_count": len(chunk_text),
                "word_count": len(current_words),
            }
        )

    return chunks
