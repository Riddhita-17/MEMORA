"""Phase 6: Controlled Knowledge Graph Expansion.

Deduplicates entity mentions from MEMORA_entities.parquet, filters noisy and temporal terms,
resolves entities against curated graph entities, extracts relationships linking entities to
decisions and risks, and mounts the expanded graph onto KnowledgeGraphStore under a safe tier.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

from app.services.experts_service import is_valid_person_name

if TYPE_CHECKING:
    from app.retrieval.graph_store import KnowledgeGraphStore
    from app.services.domain_catalog import DomainCatalog

logger = logging.getLogger(__name__)

# Valid entity types for enterprise knowledge graph nodes
VALID_ENTITY_TYPES = frozenset(
    {"PERSON", "TECHNOLOGY", "ORGANIZATION", "TEAM", "ROLE", "CUSTOMER", "POLICY"}
)

# Generic stop terms to prevent noise from entering the graph
STOP_WORDS = frozenset(
    {
        "today", "yesterday", "tomorrow", "time", "date", "year", "month", "day",
        "system", "systems", "service", "services", "component", "components",
        "item", "items", "step", "steps", "task", "tasks", "example", "examples",
        "test", "case", "table", "chart", "note", "section", "doc", "page",
        "one", "two", "three", "first", "second", "third", "all", "each", "every",
        "none", "na", "n/a", "null", "none", "true", "false", "http", "https",
        "customer", "customers", "user", "users", "team", "teams", "role", "roles",
        "version", "versions", "issue", "issues", "level", "levels", "type", "types",
        "value", "values", "group", "groups", "name", "names", "status", "action",
        "cluster", "clusters", "node", "nodes", "block", "blocks", "breaker",
    }
)


def clean_entity_string(val: Any) -> str:
    """Strip leading/trailing markdown, punctuation, and normalize whitespace."""
    if val is None or pd.isna(val):
        return ""
    text = str(val).strip()
    cleaned = re.sub(r"^[^\w]+|[^\w]+$", "", text)
    cleaned = re.sub(r"[\r\n\t]+", " ", cleaned)
    return cleaned.strip()


def is_valid_candidate_entity(name: str, norm: str, entity_type: str) -> bool:
    """Validate whether an entity mention passes quality and noise filtering."""
    if len(name) < 3 or len(norm) < 3:
        return False
    if not re.match(r"^[A-Za-z]", name):
        return False
    if norm in STOP_WORDS or norm.isdigit() or re.match(r"^[\d\W_]+$", norm):
        return False
    if any(term in norm for term in ("http", "www.", ".json", ".yaml", ".sh", ".py", "--", "-x ")):
        return False

    if entity_type == "PERSON":
        if not is_valid_person_name(name):
            return False
        parts = name.split()
        if not all(p[0].isupper() for p in parts if p):
            return False

    return True


@dataclass
class ExpansionSummary:
    """Summary metrics of the controlled knowledge graph expansion."""

    total_raw_mentions: int = 0
    temporal_noise_filtered: int = 0
    generic_noise_filtered: int = 0
    clean_mentions_remaining: int = 0
    unique_candidates: int = 0
    salient_entities_count: int = 0
    curated_overlap_count: int = 0
    expanded_entities_count: int = 0
    decision_relationships_count: int = 0
    risk_relationships_count: int = 0
    expert_relationships_count: int = 0
    total_expanded_relationships: int = 0
    status: str = "pending"
    entities: list[dict[str, Any]] = field(default_factory=list)
    relationships: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Convert metrics to a clean API response dictionary."""
        return {
            "status": self.status,
            "total_raw_mentions": self.total_raw_mentions,
            "temporal_noise_filtered": self.temporal_noise_filtered,
            "generic_noise_filtered": self.generic_noise_filtered,
            "clean_mentions_remaining": self.clean_mentions_remaining,
            "unique_candidates": self.unique_candidates,
            "salient_entities_count": self.salient_entities_count,
            "curated_overlap_count": self.curated_overlap_count,
            "expanded_entities_count": self.expanded_entities_count,
            "decision_relationships_count": self.decision_relationships_count,
            "risk_relationships_count": self.risk_relationships_count,
            "expert_relationships_count": self.expert_relationships_count,
            "total_expanded_relationships": self.total_expanded_relationships,
        }


def expand_knowledge_graph(
    *,
    entities_parquet_path: Path,
    kg_store: KnowledgeGraphStore | None = None,
    domain_catalog: DomainCatalog | None = None,
    min_frequency: int = 2,
) -> ExpansionSummary:
    """
    Execute controlled knowledge graph expansion over MEMORA_entities.parquet.

    1. Eliminates temporal mentions (TIME) and generic noise.
    2. Groups and deduplicates by normalized entity and type.
    3. Retains entities meeting the salience threshold (frequency >= min_frequency).
    4. Resolves against curated entities to preserve core entity IDs.
    5. Links expanded entities with DomainCatalog decisions, risks, and experts.
    """
    if not entities_parquet_path.is_file():
        logger.warning("Entities parquet file not found at %s", entities_parquet_path)
        return ExpansionSummary(status="unavailable")

    try:
        df_entities = pd.read_parquet(entities_parquet_path)
    except Exception as exc:
        logger.exception("Failed to read entities parquet: %s", exc)
        return ExpansionSummary(status=f"error: {exc}")

    total_raw = len(df_entities)

    # 1. Temporal filtering
    df_no_time = df_entities[df_entities["entity_type"] != "TIME"].copy()
    temporal_filtered = total_raw - len(df_no_time)

    # 2. Entity type filtering
    df_valid_types = df_no_time[df_no_time["entity_type"].isin(VALID_ENTITY_TYPES)].copy()

    # 3. String normalization
    df_valid_types["clean_name"] = df_valid_types["entity"].apply(clean_entity_string)
    df_valid_types["clean_norm"] = (
        df_valid_types["normalized_entity"].apply(clean_entity_string).str.lower()
    )

    # 4. Noise filtering
    valid_mask = [
        is_valid_candidate_entity(name, norm, etype)
        for name, norm, etype in zip(
            df_valid_types["clean_name"],
            df_valid_types["clean_norm"],
            df_valid_types["entity_type"],
        )
    ]
    df_clean = df_valid_types[valid_mask].copy()
    generic_filtered = len(df_valid_types) - len(df_clean)

    # 5. Group and deduplicate
    grouped = df_clean.groupby(["clean_norm", "entity_type"]).agg(
        mention_count=("chunk_id", "count"),
        unique_chunks=("chunk_id", lambda x: sorted(list(set(x)))),
        canonical_name=("clean_name", lambda x: x.value_counts().index[0]),
    ).reset_index()

    unique_candidates = len(grouped)

    # 6. Salience thresholding
    salient = grouped[grouped["mention_count"] >= min_frequency].copy()
    salient_count = len(salient)

    # 7. Check curated entity overlap
    curated_names: dict[str, str] = {}
    if kg_store is not None:
        curated_names = {
            clean_entity_string(e["canonical_name"]).lower(): e["entity_id"]
            for e in kg_store._entities
            if "canonical_name" in e and "entity_id" in e
        }

    expanded_entities: list[dict[str, Any]] = []
    entity_lookup: dict[str, str] = {}
    overlap_count = 0

    for _, row in salient.iterrows():
        norm = row["clean_norm"]
        can = row["canonical_name"]
        etype = row["entity_type"]

        if norm in curated_names:
            entity_lookup[norm] = curated_names[norm]
            overlap_count += 1
        elif can.lower() in curated_names:
            entity_lookup[can.lower()] = curated_names[can.lower()]
            overlap_count += 1
        else:
            eid = f"EXP_E{len(expanded_entities) + 1:04d}"
            entity_lookup[norm] = eid
            expanded_entities.append(
                {
                    "entity_id": eid,
                    "canonical_name": can,
                    "surface_form": can,
                    "entity_type": etype,
                    "validation_status": "EXPANDED",
                    "tier": "expanded",
                    "mention_count": int(row["mention_count"]),
                    "source_chunks": row["unique_chunks"][:10],
                    "source_chunk_id": row["unique_chunks"][0] if row["unique_chunks"] else "",
                    "source_document": "MEMORA Corpus",
                    "confidence": "HIGH" if row["mention_count"] >= 5 else "MEDIUM",
                }
            )

    # 8. Relational synthesis
    expanded_relationships: list[dict[str, Any]] = []
    seen_rel_keys: set[tuple[str, str, str]] = set()

    decision_rel_count = 0
    risk_rel_count = 0
    expert_rel_count = 0

    if domain_catalog is not None:
        # A. Relate Experts to documents/systems
        for exp in domain_catalog.experts:
            name_norm = clean_entity_string(exp.get("name", "")).lower()
            if name_norm in entity_lookup:
                src_id = entity_lookup[name_norm]
                for ev in exp.get("evidence", []):
                    doc_id = ev.get("doc_id") or ""
                    role = ev.get("role") or "Contributor"
                    rel_type = (
                        "OWNS"
                        if "Owner" in role
                        else ("REVIEWS" if "Review" in role else "RESPONSIBLE_FOR")
                    )
                    key = (src_id, rel_type, doc_id)
                    if doc_id and key not in seen_rel_keys:
                        seen_rel_keys.add(key)
                        expert_rel_count += 1
                        expanded_relationships.append(
                            {
                                "relationship_id": f"EXP_R{len(expanded_relationships) + 1:04d}",
                                "source_entity_id": src_id,
                                "source_entity": exp.get("name"),
                                "source": exp.get("name"),
                                "source_surface_form": exp.get("name"),
                                "relationship": rel_type,
                                "target_entity_id": f"DOC_{doc_id[:12]}",
                                "target_entity": ev.get("document_title", f"Document {doc_id[:8]}"),
                                "target": ev.get("document_title", f"Document {doc_id[:8]}"),
                                "target_surface_form": ev.get("document_title", f"Document {doc_id[:8]}"),
                                "target_type": "DOCUMENT",
                                "validation_status": "EXPANDED",
                                "tier": "expanded",
                                "source_doc_id": doc_id,
                                "evidence": f"{exp.get('name')} documented as {role} in {ev.get('document_title')}",
                                "confidence": "HIGH",
                            }
                        )

        # B. Relate Entities to Decisions
        for d in domain_catalog.decisions:
            text_clean = (
                clean_entity_string(d.get("decision", ""))
                + " "
                + clean_entity_string(d.get("title", ""))
            ).lower()
            for norm, eid in entity_lookup.items():
                if len(norm) >= 4 and norm in text_clean:
                    key = (eid, "MADE_DECISION", d["id"])
                    if key not in seen_rel_keys:
                        seen_rel_keys.add(key)
                        decision_rel_count += 1
                        expanded_relationships.append(
                            {
                                "relationship_id": f"EXP_R{len(expanded_relationships) + 1:04d}",
                                "source_entity_id": eid,
                                "source_entity": norm.title(),
                                "source": norm.title(),
                                "source_surface_form": norm.title(),
                                "relationship": "MADE_DECISION",
                                "target_entity_id": d["id"],
                                "target_entity": d.get("title", "Decision")[:60],
                                "target": d.get("title", "Decision")[:60],
                                "target_surface_form": d.get("title", "Decision")[:60],
                                "target_type": "DECISION",
                                "validation_status": "EXPANDED",
                                "tier": "expanded",
                                "source_doc_id": d.get("doc_id", ""),
                                "source_chunk_id": d.get("chunk_id", ""),
                                "evidence": d.get("decision", "")[:250],
                                "confidence": "HIGH",
                            }
                        )

        # C. Relate Entities to Risks
        for r in domain_catalog.risks:
            is_high_sev = r.get("priority_level") in {
                "Critical",
                "High",
                "CRITICAL",
                "HIGH",
            } or r.get("severity") in {"Critical", "High"}
            if is_high_sev:
                text_clean = (
                    clean_entity_string(r.get("risk", ""))
                    + " "
                    + clean_entity_string(r.get("title", ""))
                ).lower()
                for norm, eid in entity_lookup.items():
                    if len(norm) >= 4 and norm in text_clean:
                        key = (eid, "HAS_RISK", r["id"])
                        if key not in seen_rel_keys:
                            seen_rel_keys.add(key)
                            risk_rel_count += 1
                            expanded_relationships.append(
                                {
                                    "relationship_id": f"EXP_R{len(expanded_relationships) + 1:04d}",
                                    "source_entity_id": eid,
                                    "source_entity": norm.title(),
                                    "source": norm.title(),
                                    "source_surface_form": norm.title(),
                                    "relationship": "HAS_RISK",
                                    "target_entity_id": r["id"],
                                    "target_entity": r.get("title", "Risk Signal")[:60],
                                    "target": r.get("title", "Risk Signal")[:60],
                                    "target_surface_form": r.get("title", "Risk Signal")[:60],
                                    "target_type": "RISK",
                                    "validation_status": "EXPANDED",
                                    "tier": "expanded",
                                    "source_doc_id": r.get("doc_id", ""),
                                    "source_chunk_id": r.get("chunk_id", ""),
                                    "evidence": r.get("risk", "")[:250],
                                    "confidence": "HIGH",
                                }
                            )

    total_relationships = len(expanded_relationships)
    logger.info(
        "KG Expansion completed: raw=%d, salient=%d, new_entities=%d, overlap=%d, rels=%d",
        total_raw,
        salient_count,
        len(expanded_entities),
        overlap_count,
        total_relationships,
    )

    summary = ExpansionSummary(
        total_raw_mentions=total_raw,
        temporal_noise_filtered=temporal_filtered,
        generic_noise_filtered=generic_filtered,
        clean_mentions_remaining=len(df_clean),
        unique_candidates=unique_candidates,
        salient_entities_count=salient_count,
        curated_overlap_count=overlap_count,
        expanded_entities_count=len(expanded_entities),
        decision_relationships_count=decision_rel_count,
        risk_relationships_count=risk_rel_count,
        expert_relationships_count=expert_rel_count,
        total_expanded_relationships=total_relationships,
        status="available",
        entities=expanded_entities,
        relationships=expanded_relationships,
    )

    if kg_store is not None:
        kg_store.attach_expanded_graph(
            expanded_entities=expanded_entities,
            expanded_relationships=expanded_relationships,
            summary=summary.to_dict(),
        )

    return summary
