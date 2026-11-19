"""Unified Experts service combining document extraction and verified Knowledge Graph ownership."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

import pandas as pd

from app.services.corpus_utils import clean_text, get_document_text

if TYPE_CHECKING:
    from app.retrieval.graph_store import KnowledgeGraphStore
    from app.retrieval.hybrid_retriever import HybridRetriever

# Preserved from purvaja Memora/backend/app/services/experts_service.py
PERSON_PATTERNS: list[tuple[str, str]] = [
    (
        "Document Owner",
        r"document owner\s*:\s*(?:\*\*\s*)?([A-Z][a-z]+(?:[^\S\r\n]+[A-Z][a-z]+){1,2})",
    ),
    (
        "Reviewer",
        r"reviewer\s*:\s*(?:\*\*\s*)?([A-Z][a-z]+(?:[^\S\r\n]+[A-Z][a-z]+){1,2})",
    ),
    (
        "Contact",
        r"contact\s*:\s*(?:\*\*\s*)?([A-Z][a-z]+(?:[^\S\r\n]+[A-Z][a-z]+){1,2})",
    ),
    (
        "Escalation Owner",
        r"escalation owner\s*:\s*(?:\*\*\s*)?([A-Z][a-z]+(?:[^\S\r\n]+[A-Z][a-z]+){1,2})",
    ),
]

INVALID_STARTS = {
    "document",
    "owner",
    "reviewer",
    "contact",
    "escalation",
    "status",
    "team",
    "squad",
    "support",
    "security",
    "compliance",
    "enterprise",
    "release",
    "engineering",
    "architecture",
    "knowledge",
    "production",
    "operations",
    "platform",
    "infrastructure",
}

INVALID_TERMS = {
    "owner",
    "team",
    "squad",
    "support",
    "security",
    "compliance",
    "engineering",
    "operations",
    "lead",
    "manager",
    "review",
    "contact",
    "status",
    "internal",
    "external",
    "customer",
    "enterprise",
    "production",
    "runbook",
    "guide",
    "policy",
    "checklist",
    "summary",
    "notes",
}

# Preserved from Riddhita KG memora/reasoning/experts.py
EXPERT_RELATIONSHIPS = {
    "OWNS",
    "RESPONSIBLE_FOR",
    "MANAGES",
    "REVIEWS",
    "WORKS_ON",
}

_KG_ROLE_LABELS: dict[str, str] = {
    "OWNS": "KG Owner",
    "RESPONSIBLE_FOR": "KG Responsible",
    "MANAGES": "KG Manager",
    "REVIEWS": "Reviewer",
    "WORKS_ON": "KG Contributor",
}


def is_valid_person_name(name: str) -> bool:
    """Validate candidate extracted person name strings against role/title stop-terms."""
    parts = name.split()
    if len(parts) < 2 or len(parts) > 3:
        return False
    if parts[0].lower() in INVALID_STARTS:
        return False
    if any(part.lower() in INVALID_TERMS for part in parts):
        return False
    if any(len(part) < 2 for part in parts):
        return False
    return True


def _add_evidence(
    experts_map: dict[str, dict[str, Any]],
    *,
    name: str,
    role: str,
    document_title: str,
    source_type: str,
    context: str,
    doc_id: str | None = None,
    chunk_id: str | None = None,
    entity_id: str | None = None,
    entity_type: str | None = None,
    relationship_id: str | None = None,
    validation_status: str | None = None,
    source_kind: str = "document",
) -> None:
    key = name.casefold()
    if key not in experts_map:
        experts_map[key] = {
            "name": name,
            "roles": [],
            "evidence": [],
            "kg_verified": False,
            "entity_id": None,
            "entity_type": entity_type,
            "validation_status": None,
            "doc_ids": [],
            "relationship_ids": [],
        }

    entry = experts_map[key]
    if role and role not in entry["roles"]:
        entry["roles"].append(role)

    if doc_id and doc_id not in entry["doc_ids"]:
        entry["doc_ids"].append(doc_id)
    if entity_id:
        entry["kg_verified"] = True
        entry["entity_id"] = entry["entity_id"] or entity_id
    if entity_type and not entry["entity_type"]:
        entry["entity_type"] = entity_type
    if validation_status == "ACCEPT":
        entry["validation_status"] = "ACCEPT"
    if relationship_id and relationship_id not in entry["relationship_ids"]:
        entry["relationship_ids"].append(relationship_id)

    record = {
        "document_title": document_title or "Untitled document",
        "source_type": source_type or "Unknown source",
        "role": role,
        "context": context,
        "doc_id": doc_id,
        "chunk_id": chunk_id,
        "entity_id": entity_id,
        "relationship_id": relationship_id,
        "validation_status": validation_status,
        "source_kind": source_kind,
    }

    duplicate = any(
        existing["document_title"] == record["document_title"]
        and existing["role"] == record["role"]
        and existing["context"] == record["context"]
        and existing.get("relationship_id") == record.get("relationship_id")
        for existing in entry["evidence"]
    )
    if not duplicate:
        entry["evidence"].append(record)


def build_experts_catalog(
    cleaned_docs_df: pd.DataFrame,
    *,
    kg_store: KnowledgeGraphStore | None = None,
) -> list[dict[str, Any]]:
    """Build unified experts/ownership directory from deduplicated docs and ACCEPT KG facts."""
    experts_map: dict[str, dict[str, Any]] = {}

    for _, row in cleaned_docs_df.iterrows():
        title = clean_text(row.get("title", "")) or "Untitled document"
        source_type = clean_text(row.get("source_type", "")) or "Unknown source"
        doc_id = clean_text(row.get("doc_id", "")) or None
        content = get_document_text(row.get("content", ""))
        if not content.strip():
            continue

        for role, pattern in PERSON_PATTERNS:
            for match in re.finditer(pattern, content, re.IGNORECASE):
                candidate = clean_text(match.group(1))
                if not is_valid_person_name(candidate):
                    continue

                start = max(0, match.start() - 50)
                end = min(len(content), match.end() + 90)
                context = clean_text(content[start:end])

                _add_evidence(
                    experts_map,
                    name=candidate,
                    role=role,
                    document_title=title,
                    source_type=source_type,
                    context=context,
                    doc_id=doc_id,
                    source_kind="document",
                )

    # Enrich cleanly from strictly ACCEPT-validated KG entities and expert relationships.
    # REVIEW records are never promoted into accepted runtime knowledge.
    if kg_store is not None:
        entities, _ = kg_store.list_entities(include_review=False, limit=500)
        entity_by_id = {
            clean_text(ent.get("entity_id")): ent
            for ent in entities
            if str(ent.get("validation_status", "")).upper() == "ACCEPT"
            and clean_text(ent.get("entity_id"))
        }

        relationships, _ = kg_store.search_relationships(include_review=False, top_k=500)
        for rel in relationships:
            if str(rel.get("validation_status", "")).upper() != "ACCEPT":
                continue

            rel_type = clean_text(rel.get("relationship")).upper()
            if rel_type not in EXPERT_RELATIONSHIPS:
                continue

            source_name = clean_text(rel.get("source"))
            target_name = clean_text(rel.get("target"))
            if not source_name or not target_name:
                continue

            source_entity_id = clean_text(rel.get("source_entity_id")) or None
            source_entity = entity_by_id.get(source_entity_id or "", {})
            source_entity_type = clean_text(
                source_entity.get("entity_type") or rel.get("source_type")
            ) or None
            if source_entity_id and source_entity_id not in entity_by_id:
                # Defense in depth: ignore relationship if source entity itself was quarantined.
                continue

            role_label = _KG_ROLE_LABELS.get(rel_type, rel_type.title())
            evidence_text = clean_text(rel.get("evidence"))
            context = (
                f"{source_name} {rel_type} {target_name}"
                + (f" — {evidence_text}" if evidence_text else "")
            )

            _add_evidence(
                experts_map,
                name=source_name,
                role=role_label,
                document_title=clean_text(rel.get("source_document"))
                or clean_text(rel.get("source_doc_id"))
                or "Curated Knowledge Graph",
                source_type="Knowledge Graph (ACCEPT)",
                context=context,
                doc_id=clean_text(rel.get("source_doc_id")) or None,
                chunk_id=clean_text(rel.get("source_chunk_id")) or None,
                entity_id=source_entity_id,
                entity_type=source_entity_type,
                relationship_id=clean_text(rel.get("relationship_id")) or None,
                validation_status="ACCEPT",
                source_kind="knowledge_graph",
            )

    results = [
        {
            **record,
            "evidence_count": len(record["evidence"]),
        }
        for record in experts_map.values()
    ]
    results.sort(key=lambda item: (-item["evidence_count"], item["name"].lower()))
    return results


def filter_experts_catalog(
    experts: list[dict[str, Any]],
    *,
    query: str | None = None,
    role: str | None = None,
) -> list[dict[str, Any]]:
    """Filter cached expert records by free-text query and/or role."""
    filtered = experts

    clean_role = clean_text(role)
    if clean_role and clean_role.casefold() != "all":
        role_lower = clean_role.casefold()
        filtered = [
            item
            for item in filtered
            if any(str(r).casefold() == role_lower for r in item.get("roles", []))
        ]

    clean_q = clean_text(query).casefold()
    if clean_q:
        matched: list[dict[str, Any]] = []
        for item in filtered:
            haystack = " ".join(
                [
                    str(item.get("name", "")),
                    str(item.get("entity_id") or ""),
                    str(item.get("entity_type") or ""),
                    *[str(r) for r in item.get("roles", [])],
                    *[
                        " ".join(
                            filter(
                                None,
                                [
                                    ev.get("document_title"),
                                    ev.get("role"),
                                    ev.get("source_type"),
                                    ev.get("context"),
                                    ev.get("doc_id"),
                                    ev.get("chunk_id"),
                                ],
                            )
                        )
                        for ev in item.get("evidence", [])
                    ],
                ]
            ).casefold()
            if clean_q in haystack:
                matched.append(item)
        filtered = matched

    return filtered


def find_experts_for_query(
    question: str,
    *,
    hybrid_retriever: HybridRetriever,
) -> dict[str, Any]:
    """Query verified Knowledge Graph expert relationships via Phase 3 HybridRetriever."""
    if not question or not question.strip():
        return {
            "question": question,
            "experts": [],
            "status": "ABSTAIN",
            "message": "Please provide a valid question.",
        }

    search_res = hybrid_retriever.search(question.strip(), include_review=False, top_k=10)
    verified_facts = search_res.get("verified_graph_facts", [])

    experts: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in verified_facts:
        if str(item.get("validation_status", "")).upper() != "ACCEPT":
            continue
        relationship = str(item.get("relationship", "")).upper()
        if relationship not in EXPERT_RELATIONSHIPS:
            continue

        expert = clean_text(item.get("source", ""))
        expertise = clean_text(item.get("target", ""))
        if not expert or not expertise:
            continue

        key = (expert.lower(), relationship, expertise.lower())
        if key in seen:
            continue
        seen.add(key)

        experts.append(
            {
                "expert": expert,
                "relationship": relationship,
                "expertise": expertise,
                "evidence": clean_text(item.get("evidence", "")),
                "source_document": clean_text(item.get("source_document") or item.get("title")),
                "source_doc_id": clean_text(item.get("source_doc_id")),
                "source_chunk_id": clean_text(item.get("source_chunk_id")),
                "entity_id": clean_text(item.get("source_entity_id")),
                "relationship_id": clean_text(item.get("relationship_id")),
                "validation_status": "ACCEPT",
            }
        )

    return {
        "question": question,
        "experts": experts,
        "status": "SUCCESS" if experts else "ABSTAIN",
        "message": (
            "Verified expert relationships found."
            if experts
            else "No sufficiently verified expert relationship found."
        ),
    }
