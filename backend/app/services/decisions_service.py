"""Unified Decisions service combining ADR/log extraction and verified evidence provenance."""

from __future__ import annotations

import re
from datetime import datetime
from typing import TYPE_CHECKING, Any

import pandas as pd

from app.services.corpus_utils import (
    build_accepted_kg_doc_index,
    clean_text,
    find_matching_chunk_id,
    get_document_text,
    normalize_content,
    normalize_key,
)

if TYPE_CHECKING:
    from app.retrieval.graph_store import KnowledgeGraphStore

# Preserved from purvaja Memora/backend/app/services/decisions_service.py
DATED_DECISION_PATTERN = re.compile(
    r"^\s*(?:-|\*)?\s*(?:\*\*)?"
    r"(\d{4}-\d{2}-\d{2}|[A-Za-z]{3,9}\s+\d{1,2},\s+\d{4})"
    r"(?:\*\*)?\s*(?:\(([^)]+)\))?\s*:\s*(.+)$"
)

APPROVAL_PATTERN = re.compile(
    r"\b(?:approved|approval|signed off|sign-off|authorized|ratified)\b",
    re.IGNORECASE,
)

CHOSEN_PATTERN = re.compile(
    r"\b(?:chose|selected|decided to|adopted|standardized on|kept|retained)\b",
    re.IGNORECASE,
)

FINAL_DECISION_PATTERN = re.compile(
    r"^\s*(?:#+\s*)?(?:\*\*)?(?:decision|final decision|outcome|resolution|conclusion)"
    r"(?:\*\*)?\s*:\s*(.+)$",
    re.IGNORECASE,
)


def _parse_decision_date(date_text: str) -> datetime:
    if not date_text:
        return datetime.min
    for fmt in ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(date_text, fmt)
        except ValueError:
            continue
    return datetime.min


def _classify_category(text: str) -> str:
    lowered = text.lower()
    if any(word in lowered for word in ("architecture", "adr", "design", "migration", "cache")):
        return "Architecture"
    if any(word in lowered for word in ("approval", "sign-off", "compliance", "policy", "legal", "privacy")):
        return "Governance"
    if any(word in lowered for word in ("billing", "pricing", "credit", "refund", "contract", "enterprise")):
        return "Commercial"
    if any(word in lowered for word in ("incident", "outage", "rollback", "mitigation", "escalation", "slo")):
        return "Operations"
    return "General"


# Preserved from Riddhita KG memora/reasoning/decisions.py
def get_decision_status(text: str) -> str:
    """Determine explicit publication/approval status of a decision excerpt."""
    lowered = text.lower()
    if "published" in lowered:
        return "PUBLISHED"
    if "approved" in lowered or "approval granted" in lowered or "sign-off" in lowered:
        return "APPROVED"
    if "final decision" in lowered or "chose" in lowered or "selected" in lowered:
        return "RECORDED"
    if "pending" in lowered:
        return "PENDING"
    if "proposed" in lowered or "draft" in lowered:
        return "PROPOSED"
    return "UNCONFIRMED"


def extract_decision_rationale(text: str) -> str | None:
    """Extract explicit rationale sentence if present in decision evidence."""
    sentences = re.split(r"(?<=[.!?])\s+", text)
    markers = ("because", "due to", "rationale", "reason", "since", "in order to")
    for sentence in sentences:
        cleaned = sentence.strip()
        if any(marker in cleaned.lower() for marker in markers):
            return cleaned
    return None


def extract_decision_text_from_chunk(text: str) -> str | None:
    """Extract explicit decision/ADR sentence using Riddhita KG decision reasoning rules."""
    cleaned = clean_text(text)
    if not cleaned:
        return None

    for pattern in (
        r"(Final\s+Decision\s*:\s*[^.]+(?:\.[^.]+)?)",
        r"(Decision\s*:\s*[^.]+(?:\.[^.]+)?)",
        r"(approved\s+[^.]+)",
        r"(decided\s+to\s+[^.]+)",
    ):
        match = re.search(pattern, cleaned, re.IGNORECASE)
        if match:
            return clean_text(match.group(1))
    return None


def build_decisions_catalog(
    cleaned_docs_df: pd.DataFrame,
    *,
    chunks_df: pd.DataFrame | None = None,
    kg_store: KnowledgeGraphStore | None = None,
) -> list[dict[str, Any]]:
    """Extract documented decision events over deduplicated documents with full provenance."""
    entities_by_doc, rels_by_doc, _ = build_accepted_kg_doc_index(kg_store)
    decisions: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()

    for _, row in cleaned_docs_df.iterrows():
        title = clean_text(row.get("title", "")) or "Untitled document"
        source_type = clean_text(row.get("source_type", ""))
        doc_id = clean_text(row.get("doc_id", ""))
        content = normalize_content(get_document_text(row.get("content", "")))
        if not content.strip():
            continue

        is_adr_or_log = bool(
            re.search(r"\bADR(?:-\d+)?\s*:", title, re.IGNORECASE)
            or "decision log" in content.lower()
            or "decision log" in title.lower()
        )
        if not is_adr_or_log:
            continue

        lines = [line.strip() for line in content.splitlines() if line.strip()]
        for index, line in enumerate(lines):
            date_value: str | None = None
            actor: str | None = None
            decision_text: str | None = None
            approval_text: str | None = None

            dated_match = DATED_DECISION_PATTERN.match(line)
            final_match = FINAL_DECISION_PATTERN.match(line)

            if dated_match:
                date_value = clean_text(dated_match.group(1)) or None
                actor = clean_text(dated_match.group(2)) or None
                body = clean_text(dated_match.group(3))
                if not body:
                    continue
                if APPROVAL_PATTERN.search(body):
                    approval_text = body if not actor else f"{actor}: {body}"
                decision_text = body if not actor else f"{actor}: {body}"
            elif final_match:
                decision_text = clean_text(final_match.group(1))
                if APPROVAL_PATTERN.search(decision_text):
                    approval_text = decision_text
            elif CHOSEN_PATTERN.search(line) and not line.endswith(":"):
                decision_text = clean_text(line)
            else:
                continue

            if not decision_text:
                continue

            dedup_key = (doc_id, normalize_key(decision_text))
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            start = max(0, index - 1)
            end = min(len(lines), index + 3)
            evidence_text = clean_text(" ".join(lines[start:end]))

            if not approval_text:
                for nearby in lines[start:end]:
                    if APPROVAL_PATTERN.search(nearby):
                        approval_text = clean_text(nearby)
                        break

            chunk_id = find_matching_chunk_id(chunks_df, doc_id, decision_text)
            linked_entities = entities_by_doc.get(doc_id, [])
            linked_relationships = rels_by_doc.get(doc_id, [])

            decisions.append(
                {
                    "id": f"DEC-{len(decisions) + 1:04d}",
                    "title": title,
                    "decision": decision_text,
                    "date": date_value,
                    "category": _classify_category(f"{title} {decision_text} {evidence_text}"),
                    "status": get_decision_status(f"{decision_text} {evidence_text}"),
                    "rationale": extract_decision_rationale(evidence_text),
                    "approval": approval_text,
                    "evidence": evidence_text,
                    "source_type": source_type or None,
                    "doc_id": doc_id,
                    "chunk_id": chunk_id,
                    "linked_entity_ids": linked_entities,
                    "linked_relationship_ids": linked_relationships,
                }
            )

    decisions.sort(
        key=lambda item: (
            _parse_decision_date(item["date"] or ""),
            item["id"],
        ),
        reverse=True,
    )
    return decisions


def filter_decisions_catalog(
    decisions: list[dict[str, Any]],
    *,
    query: str | None = None,
    category: str | None = None,
    status_filter: str | None = None,
) -> list[dict[str, Any]]:
    """Filter cached decision records by query text, category, and/or lifecycle status."""
    filtered = decisions

    clean_cat = clean_text(category)
    if clean_cat and clean_cat.casefold() != "all":
        filtered = [
            item
            for item in filtered
            if str(item.get("category", "")).casefold() == clean_cat.casefold()
        ]

    clean_status = clean_text(status_filter)
    if clean_status and clean_status.casefold() != "all":
        filtered = [
            item
            for item in filtered
            if str(item.get("status", "")).casefold() == clean_status.casefold()
        ]

    clean_q = clean_text(query).casefold()
    if clean_q:
        matched: list[dict[str, Any]] = []
        for item in filtered:
            haystack = " ".join(
                filter(
                    None,
                    [
                        item.get("id"),
                        item.get("title"),
                        item.get("decision"),
                        item.get("date"),
                        item.get("category"),
                        item.get("status"),
                        item.get("approval"),
                        item.get("evidence"),
                        item.get("source_type"),
                        item.get("doc_id"),
                        item.get("chunk_id"),
                    ],
                )
            ).casefold()
            if clean_q in haystack:
                matched.append(item)
        filtered = matched

    return filtered
