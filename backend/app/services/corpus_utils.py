"""Shared corpus loading, text cleaning, and provenance linking utilities for Phase 5 services."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

if TYPE_CHECKING:
    from app.retrieval.graph_store import KnowledgeGraphStore

_REQUIRED_DOC_COLUMNS = {"doc_id", "source_type", "title", "content"}


def clean_text(value: Any) -> str:
    """Collapse internal whitespace and drop null/NaN values cleanly."""
    if value is None:
        return ""
    if isinstance(value, float) and pd.isna(value):
        return ""
    text = str(value).strip()
    if text.lower() in {"nan", "none", "null"}:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def normalize_content(content: str) -> str:
    """Convert literal escaped newline sequences into real line breaks."""
    return (
        content
        .replace("\\r\\n", "\n")
        .replace("\\n", "\n")
        .replace("\\r", "\n")
    )


def normalize_key(value: str) -> str:
    """Normalize a string into lowercase alphanumeric tokens for deduplication."""
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def get_document_text(content: Any) -> str:
    """Safely extract plain text from string, JSON-sectioned, list, or dict document content."""
    if content is None:
        return ""
    if isinstance(content, float) and pd.isna(content):
        return ""

    if isinstance(content, str):
        text = content.strip()
        if text.startswith("[") and text.endswith("]"):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, list):
                    return get_document_text(parsed)
            except (json.JSONDecodeError, TypeError, ValueError):
                pass
        return text

    if isinstance(content, (list, tuple)) or hasattr(content, "__iter__") and not isinstance(
        content, (str, bytes, dict)
    ):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict):
                parts.extend(str(v) for v in item.values() if v is not None)
            elif item is not None:
                parts.append(str(item))
        return "\n".join(parts)

    if isinstance(content, dict):
        return "\n".join(str(v) for v in content.values() if v is not None)

    return str(content)


def load_deduplicated_cleaned_documents(dataset_path: Path) -> tuple[pd.DataFrame, int]:
    """Load cleaned documents parquet and deduplicate repeated doc_id records cleanly."""
    if not dataset_path.is_file():
        raise FileNotFoundError(f"Cleaned documents dataset not found: {dataset_path}")

    df = pd.read_parquet(dataset_path)
    if not _REQUIRED_DOC_COLUMNS.issubset(df.columns):
        missing = sorted(_REQUIRED_DOC_COLUMNS - set(df.columns))
        raise ValueError(f"Dataset is missing required columns: {', '.join(missing)}")

    raw_count = len(df)
    normalized_df = df.copy()
    normalized_df["doc_id"] = normalized_df["doc_id"].astype(str).str.strip()
    dedup_df = normalized_df.drop_duplicates(subset=["doc_id"], keep="first").reset_index(drop=True)
    return dedup_df, raw_count


def find_matching_chunk_id(
    chunks_df: pd.DataFrame | None,
    doc_id: str,
    snippet: str,
) -> str | None:
    """Locate the specific chunk_id inside chunks_df containing snippet text for doc_id."""
    if chunks_df is None or chunks_df.empty or not doc_id or "doc_id" not in chunks_df.columns:
        return None

    doc_chunks = chunks_df[chunks_df["doc_id"].astype(str) == str(doc_id)]
    if doc_chunks.empty or "chunk_id" not in doc_chunks.columns:
        return None

    if "chunk_index" in doc_chunks.columns:
        doc_chunks = doc_chunks.sort_values("chunk_index")

    needle = normalize_key(clean_text(snippet))
    if not needle:
        return None

    words = needle.split()
    probes = [needle]
    if len(words) >= 6:
        probes.append(" ".join(words[:6]))
        probes.append(" ".join(words[-6:]))

    for _, row in doc_chunks.iterrows():
        haystack = normalize_key(str(row.get("content", "")))
        if not haystack:
            continue
        if any(probe and probe in haystack for probe in probes):
            return clean_text(row.get("chunk_id")) or None

    # If a document consists of only a single chunk, it is unambiguously that chunk.
    if len(doc_chunks) == 1:
        return clean_text(doc_chunks.iloc[0].get("chunk_id")) or None

    return None


def build_accepted_kg_doc_index(
    kg_store: KnowledgeGraphStore | None,
) -> tuple[dict[str, list[str]], dict[str, list[str]], int]:
    """Index strictly ACCEPT-validated KG entity_ids and relationship_ids by source_doc_id."""
    entities_by_doc: dict[str, list[str]] = {}
    relationships_by_doc: dict[str, list[str]] = {}
    quarantined_excluded = 0

    if kg_store is None:
        return entities_by_doc, relationships_by_doc, quarantined_excluded

    try:
        quarantined_excluded = int(kg_store.health().get("quarantined_count", 0))
    except Exception:
        quarantined_excluded = 0

    entities, _ = kg_store.list_entities(include_review=False, limit=500)
    for ent in entities:
        if str(ent.get("validation_status", "")).upper() != "ACCEPT":
            continue
        doc_id = clean_text(ent.get("source_doc_id"))
        entity_id = clean_text(ent.get("entity_id"))
        if doc_id and entity_id:
            entities_by_doc.setdefault(doc_id, [])
            if entity_id not in entities_by_doc[doc_id]:
                entities_by_doc[doc_id].append(entity_id)

    relationships, _ = kg_store.search_relationships(include_review=False, top_k=500)
    for rel in relationships:
        if str(rel.get("validation_status", "")).upper() != "ACCEPT":
            continue
        doc_id = clean_text(rel.get("source_doc_id"))
        rel_id = clean_text(rel.get("relationship_id"))
        if doc_id and rel_id:
            relationships_by_doc.setdefault(doc_id, [])
            if rel_id not in relationships_by_doc[doc_id]:
                relationships_by_doc[doc_id].append(rel_id)

    return entities_by_doc, relationships_by_doc, quarantined_excluded
