"""Lightweight entity and relationship extraction for uploaded enterprise documents."""

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

# Known organizational entities catalog
KNOWN_ENTITIES = {
    # Roles
    "incident commander": ("Incident Commander", "ROLE"),
    "solution engineer": ("Solution Engineer", "ROLE"),
    "model owner": ("Model Owner", "ROLE"),
    "sre on-call": ("SRE on-call", "ROLE"),
    "sre": ("SRE", "ROLE"),
    "customer success manager": ("Customer Success Manager", "ROLE"),
    "product manager": ("Product Manager", "ROLE"),
    "security reviewer": ("Security Reviewer", "ROLE"),
    "primary responder": ("Primary Responder", "ROLE"),
    "secondary responder": ("Secondary Responder", "ROLE"),
    # Departments / Teams
    "customer success": ("Customer Success", "DEPARTMENT"),
    "billing engineering": ("Billing Engineering", "DEPARTMENT"),
    "people ops": ("People Ops", "DEPARTMENT"),
    "standards team": ("Standards Team", "DEPARTMENT"),
    "infra team": ("Infra Team", "DEPARTMENT"),
    "finance": ("Finance", "DEPARTMENT"),
    "support": ("Support", "DEPARTMENT"),
    "applied ml": ("Applied ML", "DEPARTMENT"),
    "security": ("Security", "DEPARTMENT"),
    # Technology / Architecture
    "gateway": ("Gateway", "TECHNOLOGY"),
    "serving runtime": ("Serving Runtime", "TECHNOLOGY"),
    "routing": ("Routing", "TECHNOLOGY"),
    "platform control plane": ("Platform Control Plane", "TECHNOLOGY"),
    "redwood private installer": ("Redwood Private Installer", "TECHNOLOGY"),
    "helm charts": ("Helm Charts", "TECHNOLOGY"),
    "faiss": ("FAISS", "TECHNOLOGY"),
    "bm25": ("BM25", "TECHNOLOGY"),
    "okta": ("Okta", "TECHNOLOGY"),
    "kubernetes": ("Kubernetes", "TECHNOLOGY"),
    "kms": ("KMS", "TECHNOLOGY"),
    # Organization
    "redwood": ("Redwood", "ORGANIZATION"),
}

# Relationship pattern templates
RELATIONSHIP_PATTERNS = [
    (
        re.compile(
            r"([A-Za-z0-9_\-\s]{2,40}?)\s+(?:is responsible for|responsible for|handles|leads)\s+([A-Za-z0-9_\-\s]{2,50})",
            re.IGNORECASE,
        ),
        "RESPONSIBLE_FOR",
    ),
    (
        re.compile(
            r"([A-Za-z0-9_\-\s]{2,40}?)\s+(?:owns|owner of|ownership of)\s+([A-Za-z0-9_\-\s]{2,50})",
            re.IGNORECASE,
        ),
        "OWNS",
    ),
    (
        re.compile(
            r"([A-Za-z0-9_\-\s]{2,40}?)\s+(?:must be reviewed by|reviewed by|requires review from)\s+([A-Za-z0-9_\-\s]{2,50})",
            re.IGNORECASE,
        ),
        "REVIEWS",
    ),
    (
        re.compile(
            r"([A-Za-z0-9_\-\s]{2,40}?)\s+(?:uses|utilizes|relies on|connects to)\s+([A-Za-z0-9_\-\s]{2,50})",
            re.IGNORECASE,
        ),
        "USES",
    ),
    (
        re.compile(
            r"([A-Za-z0-9_\-\s]{2,40}?)\s+(?:is part of|part of|subcomponent of)\s+([A-Za-z0-9_\-\s]{2,50})",
            re.IGNORECASE,
        ),
        "PART_OF",
    ),
    (
        re.compile(
            r"([A-Za-z0-9_\-\s]{2,40}?)\s+(?:works on|working on|develops)\s+([A-Za-z0-9_\-\s]{2,50})",
            re.IGNORECASE,
        ),
        "WORKS_ON",
    ),
    (
        re.compile(
            r"([A-Za-z0-9_\-\s]{2,40}?)\s+(?:manages|manager of)\s+([A-Za-z0-9_\-\s]{2,50})",
            re.IGNORECASE,
        ),
        "MANAGES",
    ),
]


def _normalize_name(name: str) -> str:
    cleaned = re.sub(r"[*#`]+", "", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned.rstrip(" :;,.")


def extract_entities_from_text(text: str) -> list[dict[str, Any]]:
    """Scan text for recognized organizational entities."""
    found_entities: dict[str, dict[str, Any]] = {}
    lower_text = text.lower()

    for surface_form, (canonical, ent_type) in KNOWN_ENTITIES.items():
        if re.search(rf"\b{re.escape(surface_form)}\b", lower_text):
            ent_id = f"ent_{re.sub(r'[^a-z0-9]+', '_', canonical.lower()).strip('_')}"
            if ent_id not in found_entities:
                found_entities[ent_id] = {
                    "entity_id": ent_id,
                    "surface_form": surface_form,
                    "canonical_name": canonical,
                    "entity_type": ent_type,
                    "confidence": "HIGH",
                    "validation_status": "ACCEPT",
                }

    # Extract capitalized role or team definitions (e.g. "Incident Commander (IC)", "Solutions Team")
    for match in re.finditer(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})\b", text):
        phrase = match.group(1).strip()
        phrase_lower = phrase.lower()
        if phrase_lower not in KNOWN_ENTITIES and any(w in phrase_lower for w in ("lead", "manager", "team", "engineer", "director", "system", "service", "cluster", "platform")):
            ent_id = f"ent_{re.sub(r'[^a-z0-9]+', '_', phrase_lower).strip('_')}"
            if ent_id not in found_entities:
                found_entities[ent_id] = {
                    "entity_id": ent_id,
                    "surface_form": phrase,
                    "canonical_name": phrase,
                    "entity_type": "ORGANIZATION_CUSTOM",
                    "confidence": "MEDIUM",
                    "validation_status": "ACCEPT",
                }

    return list(found_entities.values())


def extract_relationships_from_chunk(
    chunk_text: str,
    *,
    doc_id: str,
    chunk_id: str,
    doc_title: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Extract verified Knowledge Graph relationships from a document chunk.

    Returns:
        (relationships, entities)
    """
    entities = extract_entities_from_text(chunk_text)
    entity_by_canonical = {e["canonical_name"].lower(): e for e in entities}
    entity_by_surface = {e["surface_form"].lower(): e for e in entities}

    relationships: list[dict[str, Any]] = []
    seen_rel_keys: set[tuple[str, str, str]] = set()

    for pattern, rel_type in RELATIONSHIP_PATTERNS:
        for match in pattern.finditer(chunk_text):
            raw_src = _normalize_name(match.group(1))
            raw_tgt = _normalize_name(match.group(2))
            if not raw_src or not raw_tgt or len(raw_src) > 50 or len(raw_tgt) > 60:
                continue

            src_lower = raw_src.lower()
            tgt_lower = raw_tgt.lower()

            src_ent = entity_by_canonical.get(src_lower) or entity_by_surface.get(src_lower)
            tgt_ent = entity_by_canonical.get(tgt_lower) or entity_by_surface.get(tgt_lower)

            src_name = src_ent["canonical_name"] if src_ent else raw_src
            src_type = src_ent["entity_type"] if src_ent else "CONCEPT"
            src_id = src_ent["entity_id"] if src_ent else f"ent_{re.sub(r'[^a-z0-9]+', '_', src_name.lower()).strip('_')}"

            tgt_name = tgt_ent["canonical_name"] if tgt_ent else raw_tgt
            tgt_type = tgt_ent["entity_type"] if tgt_ent else "CONCEPT"
            tgt_id = tgt_ent["entity_id"] if tgt_ent else f"ent_{re.sub(r'[^a-z0-9]+', '_', tgt_name.lower()).strip('_')}"

            rel_key = (src_id, rel_type, tgt_id)
            if rel_key in seen_rel_keys or src_id == tgt_id:
                continue

            seen_rel_keys.add(rel_key)

            # Extract sentence snippet as evidence
            start_pos = max(0, match.start() - 40)
            end_pos = min(len(chunk_text), match.end() + 60)
            evidence_snippet = chunk_text[start_pos:end_pos].strip()

            rel_id = f"rel_{doc_id}_{len(relationships) + 1}"
            relationships.append(
                {
                    "relationship_id": rel_id,
                    "source_entity_id": src_id,
                    "source_entity": src_name,
                    "source_type": src_type,
                    "relationship": rel_type,
                    "target_entity_id": tgt_id,
                    "target_entity": tgt_name,
                    "target_type": tgt_type,
                    "validation_status": "ACCEPT",
                    "validation_reason": "Extracted from authenticated company document upload",
                    "source_document": doc_title,
                    "source_doc_id": doc_id,
                    "source_chunk_id": chunk_id,
                    "evidence": evidence_snippet,
                    "confidence": "HIGH" if (src_ent and tgt_ent) else "MEDIUM",
                    "extraction_method": "pattern_rule",
                }
            )

    return relationships, entities
