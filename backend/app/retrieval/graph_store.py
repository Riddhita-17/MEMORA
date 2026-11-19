"""Dual-mode Knowledge Graph store: Neo4j primary with curated NetworkX CSV fallback."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import networkx as nx
import pandas as pd
from neo4j import GraphDatabase

from app.retrieval.text_matching import (
    ENTITY_ALIASES,
    calculate_graph_question_relevance,
    detect_question_topics,
    normalize_text,
)

logger = logging.getLogger(__name__)

VALID_RELATIONSHIPS = frozenset(
    {
        "OWNS",
        "RESPONSIBLE_FOR",
        "MANAGES",
        "WORKS_ON",
        "WORKS_IN",
        "USES",
        "ATTENDED",
        "MADE_DECISION",
        "DOCUMENTED_IN",
        "PART_OF",
        "RELATED_TO",
        "REVIEWS",
    }
)


def _clean_str(value: Any) -> str:
    """Convert CSV/Neo4j values cleanly without propagating pandas NaN strings."""
    if value is None or pd.isna(value):
        return ""
    text = str(value).strip()
    return "" if text.lower() == "nan" else text


def _clean_bool(value: Any) -> bool:
    if value is None or (not isinstance(value, bool) and pd.isna(value)):
        return False
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes"}


def _validation_status(value: Any) -> str:
    cleaned = _clean_str(value).upper()
    return cleaned or "UNKNOWN"


class KnowledgeGraphStore:
    """Manages verified CSV graph ingestion, NetworkX fallback, and Neo4j queries."""

    def __init__(
        self,
        *,
        entities: list[dict[str, Any]],
        relationships: list[dict[str, Any]],
        quarantined_records: list[dict[str, Any]],
        nx_graph: nx.MultiDiGraph,
        neo4j_driver: Any | None = None,
        neo4j_database: str = "neo4j",
        neo4j_configured: bool = False,
        csv_load_error: str | None = None,
    ) -> None:
        self._entities = entities
        self._entities_by_id = {e["entity_id"]: e for e in entities}
        self._relationships = relationships
        self._quarantined_records = quarantined_records
        self.nx_graph = nx_graph
        self.neo4j_driver = neo4j_driver
        self.neo4j_database = neo4j_database or "neo4j"
        self.neo4j_configured = neo4j_configured
        self.csv_load_error = csv_load_error

        self.neo4j_available = False
        self.neo4j_seeded = False
        self.neo4j_entity_count = 0
        self.neo4j_relationship_count = 0
        self.neo4j_error: str | None = None
        self.active_backend = "networkx_fallback"
        self.fallback_reason: str | None = (
            "Neo4j is not configured; using curated CSV NetworkX fallback."
            if not neo4j_configured and neo4j_driver is None
            else None
        )

        self._expanded_entities: list[dict[str, Any]] = []
        self._expanded_relationships: list[dict[str, Any]] = []
        self._expansion_summary: dict[str, Any] = {"status": "uninitialized"}

        if self.neo4j_driver is not None:
            self.refresh_neo4j_status()

    def attach_expanded_graph(
        self,
        *,
        expanded_entities: list[dict[str, Any]],
        expanded_relationships: list[dict[str, Any]],
        summary: dict[str, Any],
    ) -> None:
        """Mount Phase 6 controlled expanded knowledge graph entities and relationships."""
        self._expanded_entities = expanded_entities
        self._expanded_relationships = expanded_relationships
        self._expansion_summary = summary
        for ent in expanded_entities:
            eid = ent.get("entity_id")
            if eid and eid not in self._entities_by_id:
                self._entities_by_id[eid] = ent
        for rel in expanded_relationships:
            u = rel.get("source_entity_id")
            v = rel.get("target_entity_id")
            if u and v:
                self.nx_graph.add_edge(u, v, **rel)

    def get_expansion_summary(self) -> dict[str, Any]:
        """Return expansion summary metrics."""
        return dict(self._expansion_summary)

    @classmethod
    def from_config(
        cls,
        *,
        entities_csv: Path,
        relationships_csv: Path,
        neo4j_uri: str = "neo4j://127.0.0.1:7687",
        neo4j_user: str = "neo4j",
        neo4j_password: str = "",
        neo4j_database: str = "neo4j",
        neo4j_configured: bool = False,
        connect_timeout: float = 2.0,
        neo4j_driver: Any | None = None,
    ) -> "KnowledgeGraphStore":
        """Load curated CSVs into NetworkX and probe optional Neo4j connectivity."""
        entities, relationships, quarantined, nx_graph, csv_err = cls._load_csv_graph(
            entities_csv=entities_csv,
            relationships_csv=relationships_csv,
        )

        driver = neo4j_driver
        init_driver_err: str | None = None
        if driver is None and neo4j_configured:
            try:
                driver = GraphDatabase.driver(
                    neo4j_uri,
                    auth=(neo4j_user, neo4j_password),
                    connection_timeout=connect_timeout,
                    connection_acquisition_timeout=connect_timeout,
                )
            except Exception as exc:
                logger.warning("Failed to construct Neo4j driver: %s", type(exc).__name__)
                init_driver_err = f"{type(exc).__name__}"
                driver = None

        store = cls(
            entities=entities,
            relationships=relationships,
            quarantined_records=quarantined,
            nx_graph=nx_graph,
            neo4j_driver=driver,
            neo4j_database=neo4j_database,
            neo4j_configured=neo4j_configured or driver is not None,
            csv_load_error=csv_err,
        )
        if init_driver_err:
            store.neo4j_error = init_driver_err
            store.fallback_reason = f"Neo4j driver initialization failed ({init_driver_err}); using curated CSV NetworkX fallback."
        return store

    @staticmethod
    def _load_csv_graph(
        *,
        entities_csv: Path,
        relationships_csv: Path,
    ) -> tuple[
        list[dict[str, Any]],
        list[dict[str, Any]],
        list[dict[str, Any]],
        nx.MultiDiGraph,
        str | None,
    ]:
        entities: list[dict[str, Any]] = []
        relationships: list[dict[str, Any]] = []
        quarantined: list[dict[str, Any]] = []
        graph = nx.MultiDiGraph()
        errors: list[str] = []

        if not entities_csv.is_file():
            errors.append(f"Missing graph entities CSV: {entities_csv.name}")
        if not relationships_csv.is_file():
            errors.append(f"Missing graph relationships CSV: {relationships_csv.name}")

        seen_entity_ids: set[str] = set()
        if entities_csv.is_file():
            try:
                ent_df = pd.read_csv(entities_csv)
                for row_num, (_, row) in enumerate(ent_df.iterrows(), start=1):
                    entity_id = _clean_str(row.get("entity_id"))
                    canonical_name = _clean_str(row.get("canonical_name"))
                    entity_type = _clean_str(row.get("entity_type")) or "UNKNOWN"

                    if not entity_id or not canonical_name:
                        reason = "missing_required_entity_id_or_canonical_name"
                        quarantined.append(
                            {
                                "record_type": "entity",
                                "row_number": row_num,
                                "entity_id": entity_id,
                                "canonical_name": canonical_name,
                                "reason": reason,
                            }
                        )
                        logger.warning(
                            "Quarantined entity row %s (%s): %s",
                            row_num,
                            entity_id or "no-id",
                            reason,
                        )
                        continue

                    if entity_id in seen_entity_ids:
                        reason = "duplicate_entity_id"
                        quarantined.append(
                            {
                                "record_type": "entity",
                                "row_number": row_num,
                                "entity_id": entity_id,
                                "canonical_name": canonical_name,
                                "reason": reason,
                            }
                        )
                        logger.warning("Quarantined duplicate entity_id %s", entity_id)
                        continue

                    seen_entity_ids.add(entity_id)
                    record = {
                        "entity_id": entity_id,
                        "surface_form": _clean_str(row.get("surface_form")) or canonical_name,
                        "canonical_name": canonical_name,
                        "name": canonical_name,
                        "entity_type": entity_type,
                        "confidence": _clean_str(row.get("confidence")) or "UNKNOWN",
                        "composite_entity": _clean_bool(row.get("composite_entity")),
                        "validation_status": _validation_status(row.get("validation_status")),
                        "validation_reason": _clean_str(row.get("validation_reason")),
                        "source_relationship": _clean_str(row.get("source_relationship")),
                        "source_document": _clean_str(row.get("source_document")),
                        "source_doc_id": _clean_str(row.get("source_doc_id")),
                        "normalization_method": _clean_str(row.get("normalization_method")),
                    }
                    entities.append(record)
                    graph.add_node(entity_id, node_kind="Entity", **record)
            except Exception as exc:
                logger.warning("Failed reading graph entities CSV: %s", exc)
                errors.append(str(exc))

        if relationships_csv.is_file():
            try:
                rel_df = pd.read_csv(relationships_csv)
                for row_num, (_, row) in enumerate(rel_df.iterrows(), start=1):
                    rel_id = _clean_str(row.get("relationship_id")) or f"R{row_num:03d}"
                    source_id = _clean_str(row.get("source_entity_id"))
                    source_name = _clean_str(row.get("source_entity"))
                    source_type = _clean_str(row.get("source_type")) or "UNKNOWN"
                    rel_type = _clean_str(row.get("relationship")).upper()
                    target_id = _clean_str(row.get("target_entity_id"))
                    target_name = _clean_str(row.get("target_entity"))
                    target_type = _clean_str(row.get("target_type")) or "CONCEPT"

                    invalid_reason: str | None = None
                    if not source_name or not rel_type or not target_name:
                        invalid_reason = "missing_source_relationship_or_target"
                    elif rel_type not in VALID_RELATIONSHIPS:
                        invalid_reason = f"unsupported_relationship_type:{rel_type}"
                    elif source_id and source_id not in seen_entity_ids:
                        invalid_reason = f"unknown_source_entity_id:{source_id}"

                    if invalid_reason is not None:
                        quarantined.append(
                            {
                                "record_type": "relationship",
                                "row_number": row_num,
                                "relationship_id": rel_id,
                                "source_entity_id": source_id,
                                "source_entity": source_name,
                                "relationship": rel_type,
                                "target_entity": target_name,
                                "reason": invalid_reason,
                            }
                        )
                        logger.warning(
                            "Quarantined relationship row %s (%s): %s",
                            row_num,
                            rel_id,
                            invalid_reason,
                        )
                        continue

                    source_node_key = source_id or f"UNRESOLVED:{source_name}"
                    if source_node_key not in graph:
                        graph.add_node(
                            source_node_key,
                            node_kind="UnresolvedSource",
                            entity_id="",
                            canonical_name=source_name,
                            name=source_name,
                            entity_type=source_type,
                            validation_status=_validation_status(row.get("validation_status")),
                        )

                    target_node_key = target_id or f"CONCEPT:{target_name.lower()}"
                    if target_node_key not in graph:
                        graph.add_node(
                            target_node_key,
                            node_kind="Concept",
                            entity_id=target_id,
                            canonical_name=target_name,
                            name=target_name,
                            target_type=target_type,
                        )

                    val_status = _validation_status(row.get("validation_status"))
                    source_ent = next(
                        (e for e in entities if e["entity_id"] == source_id),
                        None,
                    )
                    rel_props = {
                        "relationship_id": rel_id,
                        "validation_status": val_status,
                        "validation_reason": _clean_str(row.get("validation_reason")),
                        "source_status": _clean_str(row.get("source_status")),
                        "original_source": _clean_str(row.get("original_source")) or source_name,
                        "original_target": _clean_str(row.get("original_target")) or target_name,
                        "source_document": _clean_str(row.get("source_document")),
                        "source_doc_id": _clean_str(row.get("source_doc_id")),
                        "source_chunk_id": _clean_str(row.get("source_chunk_id")),
                        "evidence": _clean_str(row.get("evidence")),
                        "confidence": _clean_str(row.get("confidence")) or "UNKNOWN",
                        "extraction_method": _clean_str(row.get("extraction_method")),
                    }

                    record = {
                        "relationship_id": rel_id,
                        "source_entity_id": source_id,
                        "source": source_name,
                        "source_surface_form": (
                            source_ent["surface_form"] if source_ent else source_name
                        ),
                        "source_type": source_type,
                        "relationship": rel_type,
                        "target_entity_id": target_id,
                        "target": target_name,
                        "target_type": target_type,
                        "validation_status": val_status,
                        "validation_reason": rel_props["validation_reason"],
                        "source_status": rel_props["source_status"],
                        "source_document": rel_props["source_document"],
                        "source_doc_id": rel_props["source_doc_id"],
                        "source_chunk_id": rel_props["source_chunk_id"],
                        "evidence": rel_props["evidence"],
                        "confidence": rel_props["confidence"],
                        "extraction_method": rel_props["extraction_method"],
                        "relationship_properties": rel_props,
                    }
                    relationships.append(record)
                    graph.add_edge(
                        source_node_key,
                        target_node_key,
                        key=rel_id,
                        **record,
                    )
            except Exception as exc:
                logger.warning("Failed reading graph relationships CSV: %s", exc)
                errors.append(str(exc))

        return entities, relationships, quarantined, graph, (
            "; ".join(errors) if errors else None
        )

    def refresh_neo4j_status(self) -> bool:
        """Probe Neo4j connectivity and verify whether curated graph nodes/edges exist."""
        if self.neo4j_driver is None:
            self.neo4j_available = False
            self.neo4j_seeded = False
            self.active_backend = "networkx_fallback"
            return False

        try:
            self.neo4j_driver.verify_connectivity()
            with self.neo4j_driver.session(database=self.neo4j_database) as session:
                ent_rec = session.run("MATCH (e:Entity) RETURN count(e) AS c").single()
                rel_rec = session.run("MATCH ()-[r]->() RETURN count(r) AS c").single()
                self.neo4j_entity_count = int(ent_rec["c"]) if ent_rec else 0
                self.neo4j_relationship_count = int(rel_rec["c"]) if rel_rec else 0

            self.neo4j_available = True
            self.neo4j_error = None
            if self.neo4j_relationship_count > 0 or self.neo4j_entity_count > 0:
                self.neo4j_seeded = True
                self.active_backend = "neo4j"
                self.fallback_reason = None
            else:
                self.neo4j_seeded = False
                self.active_backend = "networkx_fallback"
                self.fallback_reason = (
                    "Neo4j connected but contains 0 graph nodes/relationships; "
                    "using curated CSV NetworkX fallback."
                )
            return True
        except Exception as exc:
            err_name = type(exc).__name__
            logger.warning("Neo4j unavailable (%s); using NetworkX fallback.", err_name)
            self.neo4j_available = False
            self.neo4j_seeded = False
            self.neo4j_error = f"{err_name}: {exc}"
            self.active_backend = "networkx_fallback"
            self.fallback_reason = f"Neo4j unavailable ({err_name}); using curated CSV NetworkX fallback."
            return False

    def add_document_relationships(
        self,
        doc_id: str,
        relationships: list[dict[str, Any]],
        entities: list[dict[str, Any]],
        company_id: int | str | None = None,
    ) -> None:
        """Add dynamic KG entities and relationships extracted from an uploaded document, namespaced by company."""
        id_map: dict[str, str] = {}
        for ent in entities:
            raw_ent_id = ent["entity_id"]
            if company_id is not None and not raw_ent_id.startswith(f"c{company_id}_"):
                namespaced_id = f"c{company_id}_{raw_ent_id}"
            else:
                namespaced_id = raw_ent_id
            id_map[raw_ent_id] = namespaced_id

            if namespaced_id not in self._entities_by_id:
                record = {
                    "entity_id": namespaced_id,
                    "surface_form": ent.get("surface_form") or ent["canonical_name"],
                    "canonical_name": ent["canonical_name"],
                    "name": ent["canonical_name"],
                    "entity_type": ent.get("entity_type") or "CONCEPT",
                    "confidence": ent.get("confidence") or "HIGH",
                    "composite_entity": False,
                    "validation_status": ent.get("validation_status") or "ACCEPT",
                    "validation_reason": "Extracted from document upload",
                    "source_relationship": "",
                    "source_document": ent.get("source_document") or "",
                    "source_doc_id": doc_id,
                    "company_id": company_id,
                    "normalization_method": "pattern",
                }
                self._entities.append(record)
                self._entities_by_id[namespaced_id] = record
                self.nx_graph.add_node(namespaced_id, node_kind="Entity", **record)

        for rel in relationships:
            rel_id = rel.get("relationship_id") or f"rel_{doc_id}_{len(self._relationships) + 1}"
            if company_id is not None and not rel_id.startswith(f"c{company_id}_"):
                rel_id = f"c{company_id}_{rel_id}"

            raw_src_id = rel.get("source_entity_id") or ""
            raw_tgt_id = rel.get("target_entity_id") or ""
            src_id = id_map.get(raw_src_id, raw_src_id)
            tgt_id = id_map.get(raw_tgt_id, raw_tgt_id)
            if company_id is not None:
                if src_id and not src_id.startswith(f"c{company_id}_"):
                    src_id = f"c{company_id}_{src_id}"
                if tgt_id and not tgt_id.startswith(f"c{company_id}_"):
                    tgt_id = f"c{company_id}_{tgt_id}"

            rel_record = {
                "relationship_id": rel_id,
                "source_entity_id": src_id,
                "source": rel.get("source_entity") or rel.get("source") or "",
                "source_surface_form": rel.get("source_entity") or "",
                "source_type": rel.get("source_type") or "CONCEPT",
                "relationship": rel.get("relationship") or "RELATED_TO",
                "target_entity_id": tgt_id,
                "target": rel.get("target_entity") or rel.get("target") or "",
                "target_type": rel.get("target_type") or "CONCEPT",
                "validation_status": rel.get("validation_status") or "ACCEPT",
                "validation_reason": rel.get("validation_reason") or "Document upload",
                "source_status": "active",
                "source_document": rel.get("source_document") or "",
                "source_doc_id": doc_id,
                "source_chunk_id": rel.get("source_chunk_id") or "",
                "evidence": rel.get("evidence") or "",
                "confidence": rel.get("confidence") or "HIGH",
                "company_id": company_id,
                "extraction_method": "document_upload",
            }
            self._relationships.append(rel_record)
            if src_id and tgt_id:
                if not self.nx_graph.has_node(src_id):
                    self.nx_graph.add_node(src_id, node_kind="Entity", name=rel_record["source"], company_id=company_id)
                if not self.nx_graph.has_node(tgt_id):
                    self.nx_graph.add_node(tgt_id, node_kind="Entity", name=rel_record["target"], company_id=company_id)
                self.nx_graph.add_edge(
                    src_id,
                    tgt_id,
                    key=rel_id,
                    **rel_record,
                )

    def remove_document_relationships(
        self,
        doc_id: str,
        company_id: int | str | None = None,
    ) -> int:
        """Remove relationships and dynamic entities originating exclusively from doc_id for company_id."""
        initial_len = len(self._relationships)

        def _match_rel(r: dict[str, Any]) -> bool:
            if r.get("source_doc_id") != doc_id:
                return False
            if company_id is not None:
                r_comp = r.get("company_id")
                return r_comp is not None and str(r_comp) == str(company_id)
            return True

        self._relationships = [r for r in self._relationships if not _match_rel(r)]
        edges_to_remove = [
            (u, v, k)
            for u, v, k, data in self.nx_graph.edges(keys=True, data=True)
            if _match_rel(data)
        ]
        for u, v, k in edges_to_remove:
            if self.nx_graph.has_edge(u, v, key=k):
                self.nx_graph.remove_edge(u, v, key=k)

        def _match_ent(e: dict[str, Any]) -> bool:
            if e.get("source_doc_id") != doc_id:
                return False
            if company_id is not None:
                e_comp = e.get("company_id")
                return e_comp is not None and str(e_comp) == str(company_id)
            return True

        ents_to_remove = [e["entity_id"] for e in self._entities if _match_ent(e)]
        self._entities = [e for e in self._entities if e["entity_id"] not in ents_to_remove]
        for eid in ents_to_remove:
            self._entities_by_id.pop(eid, None)
            if self.nx_graph.has_node(eid):
                if self.nx_graph.degree(eid) == 0:
                    self.nx_graph.remove_node(eid)

        return initial_len - len(self._relationships)

    def close(self) -> None:
        """Close the pooled Neo4j driver if open."""
        if self.neo4j_driver is not None:
            try:
                self.neo4j_driver.close()
            except Exception:
                logger.warning("Failed closing Neo4j driver cleanly")
            self.neo4j_driver = None

    def sync_to_neo4j(self, *, include_review: bool = False) -> dict[str, int]:
        """Seed validated CSV entities and relationships into Neo4j using parameterized Cypher."""
        if self.neo4j_driver is None:
            raise RuntimeError("Neo4j driver is not configured.")

        self.neo4j_driver.verify_connectivity()
        entities_imported = 0
        relationships_imported = 0

        with self.neo4j_driver.session(database=self.neo4j_database) as session:
            session.run(
                "CREATE CONSTRAINT memora_entity_id IF NOT EXISTS "
                "FOR (e:Entity) REQUIRE e.entity_id IS UNIQUE"
            )
            session.run(
                "CREATE CONSTRAINT memora_concept_name IF NOT EXISTS "
                "FOR (c:Concept) REQUIRE c.name IS UNIQUE"
            )

            for entity in self._entities:
                if not include_review and entity["validation_status"] != "ACCEPT":
                    continue
                session.run(
                    """
                    MERGE (e:Entity {entity_id: $entity_id})
                    SET e.surface_form = $surface_form,
                        e.name = $canonical_name,
                        e.canonical_name = $canonical_name,
                        e.entity_type = $entity_type,
                        e.confidence = $confidence,
                        e.composite_entity = $composite_entity,
                        e.validation_status = $validation_status,
                        e.validation_reason = $validation_reason,
                        e.source_relationship = $source_relationship,
                        e.source_document = $source_document,
                        e.source_doc_id = $source_doc_id,
                        e.normalization_method = $normalization_method
                    """,
                    **entity,
                )
                entities_imported += 1

            for rel in self._relationships:
                if not include_review and rel["validation_status"] != "ACCEPT":
                    continue
                rel_type = rel["relationship"]
                if rel_type not in VALID_RELATIONSHIPS:
                    continue
                props = rel["relationship_properties"]
                cypher = f"""
                MATCH (source:Entity {{entity_id: $source_entity_id}})
                MERGE (target:Concept {{name: $target}})
                SET target.target_type = $target_type
                MERGE (source)-[r:{rel_type} {{relationship_id: $relationship_id}}]->(target)
                SET r.validation_status = $validation_status,
                    r.validation_reason = $validation_reason,
                    r.source_status = $source_status,
                    r.original_source = $original_source,
                    r.original_target = $original_target,
                    r.source_document = $source_document,
                    r.source_doc_id = $source_doc_id,
                    r.source_chunk_id = $source_chunk_id,
                    r.evidence = $evidence,
                    r.confidence = $confidence,
                    r.extraction_method = $extraction_method
                """
                session.run(
                    cypher,
                    source_entity_id=rel["source_entity_id"],
                    target=rel["target"],
                    target_type=rel["target_type"],
                    relationship_id=rel["relationship_id"],
                    validation_status=rel["validation_status"],
                    validation_reason=props["validation_reason"],
                    source_status=props["source_status"],
                    original_source=props["original_source"],
                    original_target=props["original_target"],
                    source_document=props["source_document"],
                    source_doc_id=props["source_doc_id"],
                    source_chunk_id=props["source_chunk_id"],
                    evidence=props["evidence"],
                    confidence=props["confidence"],
                    extraction_method=props["extraction_method"],
                )
                relationships_imported += 1

        self.refresh_neo4j_status()
        return {
            "entities_imported": entities_imported,
            "relationships_imported": relationships_imported,
        }

    def health_summary(self, company_id: int | str | None = None) -> dict[str, Any]:
        """Return safe entity/relationship counts, validation splits, and backend status scoped to company."""
        scoped_entities = [
            e for e in self._entities
            if e.get("company_id") is None or (company_id is not None and str(e.get("company_id")) == str(company_id))
        ] if company_id is not None else list(self._entities)

        scoped_rels = [
            r for r in self._relationships
            if r.get("company_id") is None or (company_id is not None and str(r.get("company_id")) == str(company_id))
        ] if company_id is not None else list(self._relationships)

        accept_entities = sum(1 for e in scoped_entities if e["validation_status"] == "ACCEPT")
        review_entities = sum(1 for e in scoped_entities if e["validation_status"] == "REVIEW")
        accept_rels = sum(
            1 for r in scoped_rels if r["validation_status"] == "ACCEPT"
        )
        review_rels = sum(
            1 for r in scoped_rels if r["validation_status"] == "REVIEW"
        )

        entity_type_counts: dict[str, int] = {}
        for entity in scoped_entities:
            et = entity["entity_type"]
            entity_type_counts[et] = entity_type_counts.get(et, 0) + 1

        relationship_type_counts: dict[str, int] = {}
        for rel in scoped_rels:
            rt = rel["relationship"]
            relationship_type_counts[rt] = relationship_type_counts.get(rt, 0) + 1

        return {
            "active_backend": self.active_backend,
            "neo4j_configured": self.neo4j_configured,
            "neo4j_available": self.neo4j_available,
            "neo4j_seeded": self.neo4j_seeded,
            "neo4j_entity_count": self.neo4j_entity_count,
            "neo4j_relationship_count": self.neo4j_relationship_count,
            "fallback_reason": self.fallback_reason,
            "csv_load_error": self.csv_load_error,
            "curated_counts": {
                "entities_total": len(scoped_entities),
                "entities_accept": accept_entities,
                "entities_review": review_entities,
                "relationships_total": len(scoped_rels),
                "relationships_accept": accept_rels,
                "relationships_review": review_rels,
                "networkx_nodes": len(scoped_entities),
                "networkx_edges": len(scoped_rels),
            },
            "quarantined_count": len(self._quarantined_records),
            "quarantined_records": list(self._quarantined_records),
            "entity_type_counts": entity_type_counts,
            "relationship_type_counts": relationship_type_counts,
        }

    def _fetch_entities_neo4j(self) -> tuple[list[dict[str, Any]], str]:
        if self.active_backend != "neo4j" or self.neo4j_driver is None:
            return [dict(e) for e in self._entities], "networkx_fallback"

        try:
            rows: list[dict[str, Any]] = []
            with self.neo4j_driver.session(database=self.neo4j_database) as session:
                records = session.run(
                    """
                    MATCH (e:Entity)
                    RETURN
                        coalesce(e.entity_id, '') AS entity_id,
                        coalesce(e.surface_form, e.canonical_name, e.name, '') AS surface_form,
                        coalesce(e.canonical_name, e.name, '') AS canonical_name,
                        coalesce(e.entity_type, 'UNKNOWN') AS entity_type,
                        coalesce(e.confidence, 'UNKNOWN') AS confidence,
                        coalesce(e.composite_entity, false) AS composite_entity,
                        coalesce(e.validation_status, 'ACCEPT') AS validation_status,
                        coalesce(e.validation_reason, '') AS validation_reason,
                        coalesce(e.source_relationship, '') AS source_relationship,
                        coalesce(e.source_document, '') AS source_document,
                        coalesce(e.source_doc_id, '') AS source_doc_id,
                        coalesce(e.normalization_method, '') AS normalization_method
                    ORDER BY entity_id ASC
                    """
                )
                for rec in records:
                    eid = _clean_str(rec["entity_id"])
                    csv_meta = self._entities_by_id.get(eid, {})
                    rows.append(
                        {
                            "entity_id": eid,
                            "surface_form": _clean_str(rec["surface_form"]) or csv_meta.get("surface_form", ""),
                            "canonical_name": _clean_str(rec["canonical_name"]) or csv_meta.get("canonical_name", ""),
                            "name": _clean_str(rec["canonical_name"]) or csv_meta.get("canonical_name", ""),
                            "entity_type": _clean_str(rec["entity_type"]) or csv_meta.get("entity_type", "UNKNOWN"),
                            "confidence": _clean_str(rec["confidence"]) or csv_meta.get("confidence", "UNKNOWN"),
                            "composite_entity": bool(rec["composite_entity"]),
                            "validation_status": _validation_status(rec["validation_status"]),
                            "validation_reason": _clean_str(rec["validation_reason"]),
                            "source_relationship": _clean_str(rec["source_relationship"]) or csv_meta.get("source_relationship", ""),
                            "source_document": _clean_str(rec["source_document"]) or csv_meta.get("source_document", ""),
                            "source_doc_id": _clean_str(rec["source_doc_id"]) or csv_meta.get("source_doc_id", ""),
                            "normalization_method": _clean_str(rec["normalization_method"]) or csv_meta.get("normalization_method", ""),
                        }
                    )
            return rows, "neo4j"
        except Exception as exc:
            logger.warning(
                "Neo4j entity query failed (%s); falling back to NetworkX.",
                type(exc).__name__,
            )
            self.neo4j_available = False
            self.active_backend = "networkx_fallback"
            self.fallback_reason = f"Neo4j query error ({type(exc).__name__}); using NetworkX fallback."
            return [dict(e) for e in self._entities], "networkx_fallback"

    def _fetch_relationships_neo4j(self) -> tuple[list[dict[str, Any]], str]:
        if self.active_backend != "neo4j" or self.neo4j_driver is None:
            return [dict(r) for r in self._relationships], "networkx_fallback"

        try:
            rows: list[dict[str, Any]] = []
            with self.neo4j_driver.session(database=self.neo4j_database) as session:
                records = session.run(
                    """
                    MATCH (s)-[r]->(t)
                    RETURN
                        coalesce(s.entity_id, '') AS source_entity_id,
                        coalesce(s.canonical_name, s.name, 'Unknown') AS source,
                        coalesce(s.surface_form, s.canonical_name, s.name, '') AS source_surface_form,
                        coalesce(s.entity_type, head(labels(s)), 'UNKNOWN') AS source_type,
                        type(r) AS relationship,
                        coalesce(t.entity_id, '') AS target_entity_id,
                        coalesce(t.canonical_name, t.name, 'Unknown') AS target,
                        coalesce(t.target_type, head(labels(t)), 'CONCEPT') AS target_type,
                        properties(r) AS relationship_properties
                    """
                )
                for idx, rec in enumerate(records, start=1):
                    props = {
                        k: _clean_str(v)
                        for k, v in dict(rec["relationship_properties"] or {}).items()
                    }
                    src_id = _clean_str(rec["source_entity_id"])
                    src_name = _clean_str(rec["source"])
                    rel_type = _clean_str(rec["relationship"]).upper()
                    tgt_name = _clean_str(rec["target"])
                    rel_id = props.get("relationship_id") or self._lookup_rel_id(
                        src_id, src_name, rel_type, tgt_name, idx
                    )
                    props["relationship_id"] = rel_id
                    rows.append(
                        {
                            "relationship_id": rel_id,
                            "source_entity_id": src_id,
                            "source": src_name,
                            "source_surface_form": _clean_str(rec["source_surface_form"]) or src_name,
                            "source_type": _clean_str(rec["source_type"]) or "UNKNOWN",
                            "relationship": rel_type,
                            "target_entity_id": _clean_str(rec["target_entity_id"]),
                            "target": tgt_name,
                            "target_type": _clean_str(rec["target_type"]) or "CONCEPT",
                            "validation_status": _validation_status(props.get("validation_status") or "ACCEPT"),
                            "validation_reason": props.get("validation_reason", ""),
                            "source_status": props.get("source_status", ""),
                            "source_document": props.get("source_document", ""),
                            "source_doc_id": props.get("source_doc_id", ""),
                            "source_chunk_id": props.get("source_chunk_id", ""),
                            "evidence": props.get("evidence", ""),
                            "confidence": props.get("confidence", "UNKNOWN"),
                            "extraction_method": props.get("extraction_method", ""),
                            "relationship_properties": props,
                        }
                    )
            return rows, "neo4j"
        except Exception as exc:
            logger.warning(
                "Neo4j relationship query failed (%s); falling back to NetworkX.",
                type(exc).__name__,
            )
            self.neo4j_available = False
            self.active_backend = "networkx_fallback"
            self.fallback_reason = f"Neo4j query error ({type(exc).__name__}); using NetworkX fallback."
            return [dict(r) for r in self._relationships], "networkx_fallback"

    def _lookup_rel_id(
        self,
        source_entity_id: str,
        source_name: str,
        rel_type: str,
        target_name: str,
        fallback_idx: int,
    ) -> str:
        """Recover canonical CSV relationship_id when Neo4j edges predate relationship_id."""
        for rel in self._relationships:
            if (
                rel["relationship"] == rel_type
                and rel["target"].lower() == target_name.lower()
                and (
                    (source_entity_id and rel["source_entity_id"] == source_entity_id)
                    or rel["source"].lower() == source_name.lower()
                )
            ):
                return rel["relationship_id"]
        return f"NEO4J_{fallback_idx:03d}"

    def list_entities(
        self,
        *,
        query: str | None = None,
        entity_type: str | None = None,
        include_review: bool = False,
        include_expanded: bool = False,
        provenance: str | None = None,
        page: int = 1,
        page_size: int | None = None,
        limit: int = 50,
        company_id: int | str | None = None,
    ) -> tuple[list[dict[str, Any]], str]:
        """List or search graph entities from Neo4j or NetworkX fallback, scoped to company."""
        rows, backend = self._fetch_entities_neo4j()
        if include_expanded and self._expanded_entities:
            rows = rows + [dict(e) for e in self._expanded_entities]

        filtered: list[dict[str, Any]] = []
        norm_type = entity_type.strip().upper() if entity_type else None
        norm_q = normalize_text(query) if query else ""
        norm_prov = provenance.strip().lower() if provenance else None
        q_tokens = [tok for tok in norm_q.split() if len(tok) > 1]

        for row in rows:
            status = row.get("validation_status", "UNKNOWN")
            if not include_review and status != "ACCEPT" and not (include_expanded and status == "EXPANDED"):
                continue
            if norm_type and row["entity_type"].upper() != norm_type:
                continue
            row_company = row.get("company_id")
            if row_company is not None and str(row_company) != str(company_id):
                continue
            tier = row.get("tier", "curated")
            if norm_prov == "shared" and (row_company is not None or tier == "expanded"):
                continue
            if norm_prov == "company" and row_company is None:
                continue
            if norm_prov == "expanded" and tier != "expanded":
                continue

            item = dict(row)
            item["graph_backend"] = backend
            item["tier"] = tier
            item["provenance"] = (
                "expanded_corpus"
                if tier == "expanded"
                else ("shared_baseline" if row_company is None else "company_uploaded")
            )
            if not norm_q:
                item["score"] = 1.0
                filtered.append(item)
                continue

            aliases = ENTITY_ALIASES.get(normalize_text(row.get("canonical_name", "")), [])
            searchable = " ".join(
                [
                    str(row.get("entity_id", "")).lower(),
                    normalize_text(row.get("canonical_name", "")),
                    normalize_text(row.get("surface_form", "")),
                    normalize_text(row.get("entity_type", "")),
                    normalize_text(row.get("source_document", "")),
                    *(normalize_text(a) for a in aliases),
                ]
            )
            score = 0.0
            if norm_q == str(row.get("entity_id", "")).lower():
                score += 5.0
            if norm_q in normalize_text(row.get("canonical_name", "")) or norm_q in normalize_text(
                row.get("surface_form", "")
            ):
                score += 3.0
            token_hits = sum(1 for tok in q_tokens if tok in searchable)
            score += token_hits * 1.0
            if score > 0:
                item["score"] = round(score, 4)
                filtered.append(item)

        if norm_q:
            filtered.sort(key=lambda item: (item["score"], item["entity_id"]), reverse=True)
        else:
            filtered.sort(key=lambda item: item["entity_id"])

        if page_size and page_size > 0:
            offset = max(0, (page - 1) * page_size)
            return filtered[offset : offset + page_size], backend

        return filtered[: max(limit, 0)], backend

    def search_relationships(
        self,
        *,
        query: str | None = None,
        relationship_type: str | None = None,
        source_id: str | None = None,
        target_id: str | None = None,
        include_review: bool = False,
        include_expanded: bool = False,
        provenance: str | None = None,
        page: int = 1,
        page_size: int | None = None,
        top_k: int = 15,
        limit: int | None = None,
        company_id: int | str | None = None,
    ) -> tuple[list[dict[str, Any]], str]:
        """List or rank graph relationships from Neo4j or NetworkX fallback, scoped to company."""
        rows, backend = self._fetch_relationships_neo4j()
        if include_expanded and self._expanded_relationships:
            rows = rows + [dict(r) for r in self._expanded_relationships]

        norm_rel_type = relationship_type.strip().upper() if relationship_type else None
        norm_prov = provenance.strip().lower() if provenance else None
        cleaned_query = (query or "").strip()
        effective_limit = limit if limit is not None else top_k

        topics = detect_question_topics(cleaned_query) if cleaned_query else set()
        concepts: set[str] = set()
        if "CUSTOMER_COMMUNICATION" in topics:
            concepts.update(["communication", "communications", "updates", "customer"])
        if "PRIVATE_ACCOUNT" in topics:
            concepts.update(["private", "dedicated", "enterprise"])
        if "RESPONSIBILITY" in topics:
            concepts.update(["owns", "responsible", "manages"])

        norm_q = normalize_text(cleaned_query)
        q_tokens = [tok for tok in norm_q.split() if len(tok) > 1]

        results: list[dict[str, Any]] = []
        for row in rows:
            status = row.get("validation_status", "UNKNOWN")
            if not include_review and status != "ACCEPT" and not (include_expanded and status == "EXPANDED"):
                continue
            if norm_rel_type and row["relationship"].upper() != norm_rel_type:
                continue
            row_company = row.get("company_id")
            if row_company is not None and str(row_company) != str(company_id):
                continue
            tier = row.get("tier", "curated")
            if norm_prov == "shared" and (row_company is not None or tier == "expanded"):
                continue
            if norm_prov == "company" and row_company is None:
                continue
            if norm_prov == "expanded" and tier != "expanded":
                continue

            if source_id:
                sid_norm = source_id.strip().lower()
                row_sid = (row.get("source_entity_id") or "").lower()
                row_src = (row.get("source") or "").lower()
                if sid_norm not in (row_sid, row_src):
                    continue

            if target_id:
                tid_norm = target_id.strip().lower()
                row_tid = (row.get("target_entity_id") or "").lower()
                row_tgt = (row.get("target") or "").lower()
                if tid_norm not in (row_tid, row_tgt):
                    continue

            item = dict(row)
            item["graph_backend"] = backend
            item["tier"] = tier
            item["provenance"] = (
                "expanded_corpus"
                if tier == "expanded"
                else ("shared_baseline" if row_company is None else "company_uploaded")
            )

            if not cleaned_query:
                item["question_relevance"] = 0.0
                item["score"] = 1.0
                results.append(item)
                continue

            src_str = str(row.get("source") or row.get("source_entity") or "")
            src_surf = str(row.get("source_surface_form") or src_str)
            tgt_str = str(row.get("target") or row.get("target_entity") or "")
            text = normalize_text(
                f"{row.get('relationship_id', '')} {row.get('source_entity_id', '')} "
                f"{src_str} {src_surf} "
                f"{row.get('relationship', '')} {tgt_str} {row.get('evidence', '')}"
            )
            concept_score = sum(1 for c in concepts if c in text)
            alias_hits = sum(
                1
                for alias in ENTITY_ALIASES.get(normalize_text(src_str), [])
                if normalize_text(alias) in norm_q
            )
            token_hits = sum(1 for tok in q_tokens if tok in text)
            q_rel = calculate_graph_question_relevance(cleaned_query, row)
            final_score = concept_score + alias_hits * 2 + token_hits * 0.5 + q_rel * 10.0
            if final_score <= 0:
                continue

            item["question_relevance"] = q_rel
            item["score"] = round(final_score, 4)
            results.append(item)

        if cleaned_query:
            results.sort(
                key=lambda item: (item["score"], item["relationship_id"]),
                reverse=True,
            )
        else:
            results.sort(key=lambda item: item["relationship_id"])

        if page_size and page_size > 0:
            offset = max(0, (page - 1) * page_size)
            return results[offset : offset + page_size], backend

        return results[: max(effective_limit, 0)], backend

    def get_entity_detail(
        self,
        entity_id: str,
        *,
        company_id: int | str | None = None,
        include_review: bool = False,
    ) -> dict[str, Any] | None:
        """Retrieve full details of an entity, including incoming/outgoing edges and connected entities."""
        target_id_norm = entity_id.strip()
        if not target_id_norm:
            return None

        namespaced_target = f"c{company_id}_{target_id_norm.lower()}" if company_id is not None else None

        entity = None
        for ent in self._entities + self._expanded_entities:
            ent_c = ent.get("company_id")
            if ent_c is not None and str(ent_c) != str(company_id):
                continue
            eid_lower = ent["entity_id"].lower()
            if (
                eid_lower == target_id_norm.lower()
                or (namespaced_target and eid_lower == namespaced_target)
                or ent["canonical_name"].lower() == target_id_norm.lower()
            ):
                entity = ent
                break

        if entity is None:
            return None

        ent_company = entity.get("company_id")
        if ent_company is not None and str(ent_company) != str(company_id):
            return None

        if not include_review and entity.get("validation_status") == "REVIEW":
            return None

        canonical_eid = entity["entity_id"]
        canonical_name = entity["canonical_name"]

        incoming: list[dict[str, Any]] = []
        outgoing: list[dict[str, Any]] = []
        connected_map: dict[str, dict[str, Any]] = {}

        for rel in self._relationships + self._expanded_relationships:
            rel_company = rel.get("company_id")
            if rel_company is not None and str(rel_company) != str(company_id):
                continue
            if not include_review and rel.get("validation_status") == "REVIEW":
                continue

            rel_item = dict(rel)
            rel_item["provenance"] = (
                "shared_baseline" if rel_company is None else "company_uploaded"
            )

            is_src = (
                rel.get("source_entity_id") == canonical_eid
                or (rel.get("source") or "").lower() == canonical_name.lower()
            )
            is_tgt = (
                rel.get("target_entity_id") == canonical_eid
                or (rel.get("target") or "").lower() == canonical_name.lower()
            )

            if is_src:
                outgoing.append(rel_item)
                target_key = rel.get("target_entity_id") or rel.get("target") or "Unknown"
                if target_key not in connected_map:
                    connected_map[target_key] = {
                        "entity_id": rel.get("target_entity_id") or "",
                        "name": rel.get("target") or "",
                        "entity_type": rel.get("target_type") or "CONCEPT",
                        "relationship_types": [rel.get("relationship") or ""],
                        "direction": "outgoing",
                        "connection_count": 1,
                    }
                else:
                    connected_map[target_key]["connection_count"] += 1
                    rel_type = rel.get("relationship") or ""
                    if rel_type and rel_type not in connected_map[target_key]["relationship_types"]:
                        connected_map[target_key]["relationship_types"].append(rel_type)

            if is_tgt:
                incoming.append(rel_item)
                source_key = rel.get("source_entity_id") or rel.get("source") or "Unknown"
                if source_key not in connected_map:
                    connected_map[source_key] = {
                        "entity_id": rel.get("source_entity_id") or "",
                        "name": rel.get("source") or "",
                        "entity_type": rel.get("source_type") or "UNKNOWN",
                        "relationship_types": [rel.get("relationship") or ""],
                        "direction": "incoming",
                        "connection_count": 1,
                    }
                else:
                    connected_map[source_key]["connection_count"] += 1
                    rel_type = rel.get("relationship") or ""
                    if rel_type and rel_type not in connected_map[source_key]["relationship_types"]:
                        connected_map[source_key]["relationship_types"].append(rel_type)

        degree = len(incoming) + len(outgoing)
        provenance = "shared_baseline" if ent_company is None else "company_uploaded"

        return {
            "entity_id": canonical_eid,
            "canonical_name": canonical_name,
            "name": canonical_name,
            "surface_form": entity.get("surface_form") or canonical_name,
            "entity_type": entity.get("entity_type") or "UNKNOWN",
            "confidence": entity.get("confidence") or "UNKNOWN",
            "composite_entity": bool(entity.get("composite_entity")),
            "validation_status": entity.get("validation_status") or "ACCEPT",
            "validation_reason": entity.get("validation_reason") or "",
            "provenance": provenance,
            "company_id": ent_company,
            "source_document": entity.get("source_document") or "",
            "source_doc_id": entity.get("source_doc_id") or "",
            "source_chunk_id": entity.get("source_chunk_id") or "",
            "degree": degree,
            "incoming_count": len(incoming),
            "outgoing_count": len(outgoing),
            "incoming_relationships": incoming,
            "outgoing_relationships": outgoing,
            "connected_entities": list(connected_map.values()),
        }

    def get_neighbors(
        self,
        entity_id: str,
        *,
        depth: int = 1,
        relationship_type: str | None = None,
        entity_type: str | None = None,
        include_review: bool = False,
        limit: int = 50,
        company_id: int | str | None = None,
    ) -> dict[str, Any] | None:
        """Explore neighbor subgraph from a root entity up to configurable depth (max 3)."""
        target_id_norm = entity_id.strip()
        if not target_id_norm:
            return None

        namespaced_target = f"c{company_id}_{target_id_norm.lower()}" if company_id is not None else None

        root_entity = None
        for ent in self._entities:
            ent_c = ent.get("company_id")
            if ent_c is not None and str(ent_c) != str(company_id):
                continue
            eid_lower = ent["entity_id"].lower()
            if (
                eid_lower == target_id_norm.lower()
                or (namespaced_target and eid_lower == namespaced_target)
                or ent["canonical_name"].lower() == target_id_norm.lower()
            ):
                root_entity = ent
                break

        if root_entity is None:
            return None

        root_company = root_entity.get("company_id")
        if root_company is not None and str(root_company) != str(company_id):
            return None

        if not include_review and root_entity.get("validation_status") == "REVIEW":
            return None

        safe_depth = max(1, min(depth, 3))
        safe_limit = max(1, min(limit, 200))
        norm_rel_type = relationship_type.strip().upper() if relationship_type else None
        norm_ent_type = entity_type.strip().upper() if entity_type else None

        root_key = (root_entity["entity_id"], root_entity["canonical_name"].lower())
        visited_keys = {root_key}
        nodes_collected: dict[str, dict[str, Any]] = {
            root_entity["entity_id"]: {
                "entity_id": root_entity["entity_id"],
                "name": root_entity["canonical_name"],
                "canonical_name": root_entity["canonical_name"],
                "entity_type": root_entity.get("entity_type") or "UNKNOWN",
                "validation_status": root_entity.get("validation_status") or "ACCEPT",
                "provenance": "shared_baseline" if root_company is None else "company_uploaded",
                "depth": 0,
            }
        }
        edges_collected: list[dict[str, Any]] = []
        seen_edge_ids: set[str] = set()

        queue: list[tuple[dict[str, Any], int]] = [(root_entity, 0)]

        while queue and len(nodes_collected) < safe_limit:
            curr_ent, curr_depth = queue.pop(0)
            if curr_depth >= safe_depth:
                continue

            curr_eid = curr_ent["entity_id"]
            curr_cname = curr_ent["canonical_name"].lower()

            for rel in self._relationships:
                rel_company = rel.get("company_id")
                if rel_company is not None and str(rel_company) != str(company_id):
                    continue
                if not include_review and rel.get("validation_status") == "REVIEW":
                    continue
                if norm_rel_type and rel.get("relationship", "").upper() != norm_rel_type:
                    continue

                is_source = (
                    rel.get("source_entity_id") == curr_eid
                    or (rel.get("source") or "").lower() == curr_cname
                )
                is_target = (
                    rel.get("target_entity_id") == curr_eid
                    or (rel.get("target") or "").lower() == curr_cname
                )

                if not is_source and not is_target:
                    continue

                rel_id = rel.get("relationship_id") or f"{rel.get('source')}_{rel.get('relationship')}_{rel.get('target')}"
                if rel_id not in seen_edge_ids:
                    seen_edge_ids.add(rel_id)
                    edge_dict = dict(rel)
                    edge_dict["provenance"] = (
                        "shared_baseline" if rel_company is None else "company_uploaded"
                    )
                    edges_collected.append(edge_dict)

                if is_source:
                    nbr_id = rel.get("target_entity_id") or ""
                    nbr_name = rel.get("target") or ""
                    nbr_type = rel.get("target_type") or "CONCEPT"
                else:
                    nbr_id = rel.get("source_entity_id") or ""
                    nbr_name = rel.get("source") or ""
                    nbr_type = rel.get("source_type") or "UNKNOWN"

                if norm_ent_type and nbr_type.upper() != norm_ent_type:
                    continue

                nbr_ent_record = next(
                    (
                        e
                        for e in self._entities
                        if (
                            ((nbr_id and e["entity_id"] == nbr_id)
                            or e["canonical_name"].lower() == nbr_name.lower())
                            and (e.get("company_id") is None or str(e.get("company_id")) == str(company_id))
                        )
                    ),
                    None,
                )

                nbr_company = nbr_ent_record.get("company_id") if nbr_ent_record else None
                if nbr_company is not None and str(nbr_company) != str(company_id):
                    continue
                if nbr_ent_record and not include_review and nbr_ent_record.get("validation_status") == "REVIEW":
                    continue

                nbr_node_id = nbr_id or f"concept_{nbr_name.lower().replace(' ', '_')}"
                nbr_key = (nbr_node_id, nbr_name.lower())

                if nbr_key not in visited_keys and len(nodes_collected) < safe_limit:
                    visited_keys.add(nbr_key)
                    node_entry = {
                        "entity_id": nbr_id or nbr_node_id,
                        "name": nbr_name,
                        "canonical_name": nbr_name,
                        "entity_type": nbr_type,
                        "validation_status": (
                            nbr_ent_record.get("validation_status") if nbr_ent_record else "ACCEPT"
                        ),
                        "provenance": "shared_baseline" if nbr_company is None else "company_uploaded",
                        "depth": curr_depth + 1,
                    }
                    nodes_collected[nbr_node_id] = node_entry

                    synthetic_ent = nbr_ent_record or {
                        "entity_id": nbr_id or nbr_node_id,
                        "canonical_name": nbr_name,
                        "entity_type": nbr_type,
                        "company_id": None,
                    }
                    queue.append((synthetic_ent, curr_depth + 1))

        return {
            "center_entity_id": root_entity["entity_id"],
            "center_entity_name": root_entity["canonical_name"],
            "depth": safe_depth,
            "node_count": len(nodes_collected),
            "edge_count": len(edges_collected),
            "nodes": list(nodes_collected.values()),
            "edges": edges_collected,
        }

    def get_graph_overview(
        self,
        *,
        company_id: int | str | None = None,
        include_review: bool = False,
        include_expanded: bool = False,
    ) -> dict[str, Any]:
        """Aggregate scoped Knowledge Graph metrics, distributions, and connectivity insights."""
        scoped_entities: list[dict[str, Any]] = []
        shared_ent_count = 0
        company_ent_count = 0

        entities_pool = self._entities + (self._expanded_entities if include_expanded else [])
        for ent in entities_pool:
            c_id = ent.get("company_id")
            if c_id is not None and str(c_id) != str(company_id):
                continue
            status = ent.get("validation_status")
            if not include_review and status == "REVIEW":
                continue
            if not include_expanded and status == "EXPANDED":
                continue

            scoped_entities.append(ent)
            if c_id is None:
                shared_ent_count += 1
            else:
                company_ent_count += 1

        scoped_relationships: list[dict[str, Any]] = []
        shared_rel_count = 0
        company_rel_count = 0

        relationships_pool = self._relationships + (self._expanded_relationships if include_expanded else [])
        for rel in relationships_pool:
            c_id = rel.get("company_id")
            if c_id is not None and str(c_id) != str(company_id):
                continue
            status = rel.get("validation_status")
            if not include_review and status == "REVIEW":
                continue
            if not include_expanded and status == "EXPANDED":
                continue

            scoped_relationships.append(rel)
            if c_id is None:
                shared_rel_count += 1
            else:
                company_rel_count += 1

        total_entities = len(scoped_entities)
        total_relationships = len(scoped_relationships)

        cat_counts: dict[str, int] = {}
        for ent in scoped_entities:
            cat = ent.get("entity_type") or "UNKNOWN"
            cat_counts[cat] = cat_counts.get(cat, 0) + 1

        entity_categories = [
            {
                "category": cat,
                "count": count,
                "percentage": round((count / total_entities * 100), 1) if total_entities > 0 else 0.0,
            }
            for cat, count in sorted(cat_counts.items(), key=lambda x: x[1], reverse=True)
        ]

        rel_counts: dict[str, int] = {}
        for rel in scoped_relationships:
            rt = rel.get("relationship") or "RELATED_TO"
            rel_counts[rt] = rel_counts.get(rt, 0) + 1

        relationship_types = [
            {
                "relationship_type": rt,
                "count": count,
                "percentage": round((count / total_relationships * 100), 1) if total_relationships > 0 else 0.0,
            }
            for rt, count in sorted(rel_counts.items(), key=lambda x: x[1], reverse=True)
        ]

        degree_map: dict[str, dict[str, Any]] = {}
        for ent in scoped_entities:
            eid = ent["entity_id"]
            cname = ent["canonical_name"]
            degree_map[eid] = {
                "entity_id": eid,
                "name": cname,
                "entity_type": ent.get("entity_type") or "UNKNOWN",
                "provenance": "shared_baseline" if ent.get("company_id") is None else "company_uploaded",
                "incoming": 0,
                "outgoing": 0,
                "degree": 0,
            }

        for rel in scoped_relationships:
            src_id = rel.get("source_entity_id")
            tgt_id = rel.get("target_entity_id")
            src_name = (rel.get("source") or "").lower()
            tgt_name = (rel.get("target") or "").lower()

            for eid, data in degree_map.items():
                if (src_id and src_id == eid) or data["name"].lower() == src_name:
                    data["outgoing"] += 1
                    data["degree"] += 1
                if (tgt_id and tgt_id == eid) or data["name"].lower() == tgt_name:
                    data["incoming"] += 1
                    data["degree"] += 1

        degree_list = list(degree_map.values())
        degree_list.sort(key=lambda d: d["degree"], reverse=True)
        most_connected = degree_list[:10]
        isolated = [d for d in degree_list if d["degree"] == 0]

        return {
            "workspace_company_id": company_id,
            "total_entities": total_entities,
            "shared_entities": shared_ent_count,
            "company_entities": company_ent_count,
            "expanded_entities": sum(1 for e in scoped_entities if e.get("tier") == "expanded"),
            "total_relationships": total_relationships,
            "shared_relationships": shared_rel_count,
            "company_relationships": company_rel_count,
            "expanded_relationships": sum(1 for r in scoped_relationships if r.get("tier") == "expanded"),
            "include_review": include_review,
            "include_expanded": include_expanded,
            "entity_categories": entity_categories,
            "relationship_types": relationship_types,
            "most_connected_entities": most_connected,
            "isolated_entities_count": len(isolated),
            "isolated_entities": isolated[:20],
            "active_backend": self.active_backend,
        }
