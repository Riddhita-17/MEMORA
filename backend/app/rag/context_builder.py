"""Unified RAG context builder merging Purvaja's deduplication with Phase 3 Hybrid + KG retrieval."""

from __future__ import annotations

import re
import time
from typing import Any

from app.rag.answerability import assess_answerability
from app.retrieval.hybrid_retriever import HybridRetriever


def _normalize_content(value: Any) -> str:
    """Normalize whitespace for exact-content duplicate detection."""
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _dedup_ordered(values: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for raw in values:
        item = str(raw or "").strip()
        if item and item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered


def _build_graph_facts(
    *,
    verified_graph_facts: list[dict[str, Any]],
    graph_relationships: list[dict[str, Any]],
    include_review: bool,
    max_facts: int,
) -> list[dict[str, Any]]:
    """Combine verified graph facts first, followed by remaining matched relationships."""
    ordered_raw: list[tuple[dict[str, Any], bool]] = []
    seen_rel_keys: set[tuple[str, str, str, str]] = set()

    def _rel_key(rel: dict[str, Any]) -> tuple[str, str, str, str]:
        return (
            str(rel.get("relationship_id") or ""),
            str(rel.get("source") or ""),
            str(rel.get("relationship") or ""),
            str(rel.get("target") or ""),
        )

    for rel in verified_graph_facts:
        if not isinstance(rel, dict):
            continue
        if not include_review and str(rel.get("validation_status") or "ACCEPT").upper() != "ACCEPT":
            continue
        key = _rel_key(rel)
        if key not in seen_rel_keys:
            seen_rel_keys.add(key)
            ordered_raw.append((rel, True))

    for rel in graph_relationships:
        if not isinstance(rel, dict):
            continue
        if not include_review and str(rel.get("validation_status") or "ACCEPT").upper() != "ACCEPT":
            continue
        key = _rel_key(rel)
        if key not in seen_rel_keys:
            seen_rel_keys.add(key)
            ordered_raw.append((rel, False))

    facts: list[dict[str, Any]] = []
    for rel, is_verified in ordered_raw[:max_facts]:
        idx = len(facts) + 1
        facts.append(
            {
                "graph_fact_id": f"Graph Fact {idx}",
                "relationship_id": str(rel.get("relationship_id") or ""),
                "source_entity_id": str(rel.get("source_entity_id") or ""),
                "source": str(rel.get("source") or ""),
                "source_type": str(rel.get("source_type") or ""),
                "relationship": str(rel.get("relationship") or ""),
                "target_entity_id": str(rel.get("target_entity_id") or ""),
                "target": str(rel.get("target") or ""),
                "target_type": str(rel.get("target_type") or ""),
                "validation_status": str(rel.get("validation_status") or "ACCEPT"),
                "source_document": str(rel.get("source_document") or rel.get("title") or ""),
                "source_doc_id": str(rel.get("source_doc_id") or ""),
                "source_chunk_id": str(rel.get("source_chunk_id") or ""),
                "evidence": str(rel.get("evidence") or ""),
                "confidence": str(rel.get("confidence") or "UNKNOWN"),
                "graph_backend": str(rel.get("graph_backend") or ""),
                "verified_fact": is_verified,
                "linked_evidence_id": None,
            }
        )
    return facts


def build_rag_context(
    query: str,
    *,
    hybrid_retriever: HybridRetriever | None = None,
    retrieval_result: dict[str, Any] | None = None,
    vector_top_k: int = 25,
    bm25_top_k: int = 25,
    graph_top_k: int = 15,
    top_k: int = 5,
    use_reranker: bool = True,
    include_review: bool = False,
    company_id: int | str | None = None,
    max_chars_per_chunk: int = 1800,
) -> dict[str, Any]:
    """
    Build structured hybrid + Knowledge Graph RAG context preserving full provenance.

    Keeps Purvaja's core context keys (`query`, `context`, `sources`, `num_sources`)
    while attaching `doc_id`, `chunk_id`, `entity_id`, `relationship_id`, and
    verified Knowledge Graph facts without inventing missing citations.
    """
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Query cannot be empty.")

    t_ctx0 = time.perf_counter()
    cleaned_query = query.strip()
    if retrieval_result is None:
        if hybrid_retriever is None:
            raise ValueError("Either hybrid_retriever or retrieval_result must be provided.")
        retrieval_result = hybrid_retriever.search(
            cleaned_query,
            vector_top_k=vector_top_k,
            bm25_top_k=bm25_top_k,
            graph_top_k=graph_top_k,
            top_k=max(top_k, 5),
            use_reranker=use_reranker,
            include_review=include_review,
            company_id=company_id,
        )

    chunk_lookup: dict[str, dict[str, Any]] = (
        getattr(hybrid_retriever, "chunk_lookup", None) or {}
    )
    results = retrieval_result.get("results") or []
    graph_entities = retrieval_result.get("graph_entities") or []
    graph_relationships = retrieval_result.get("graph_relationships") or []
    verified_graph_facts = retrieval_result.get("verified_graph_facts") or []

    graph_facts = _build_graph_facts(
        verified_graph_facts=verified_graph_facts,
        graph_relationships=graph_relationships,
        include_review=include_review,
        max_facts=min(max(graph_top_k, 4), 7),
    )

    facts_by_chunk: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for fact in graph_facts:
        key = (fact["source_doc_id"], fact["source_chunk_id"])
        facts_by_chunk.setdefault(key, []).append(fact)

    sources: list[dict[str, Any]] = []
    seen_chunk_keys: set[tuple[str, str]] = set()
    seen_contents: set[str] = set()

    for result in results:
        if not isinstance(result, dict):
            continue
        raw_content = str(result.get("content") or "").strip()
        if not raw_content:
            continue

        doc_id = str(result.get("doc_id") or "").strip() or "Unknown document ID"
        chunk_id = str(result.get("chunk_id") or "").strip() or "Unknown chunk ID"
        chunk_key = (doc_id, chunk_id)
        normalized_content = _normalize_content(raw_content)

        if chunk_key in seen_chunk_keys or normalized_content in seen_contents:
            continue

        seen_chunk_keys.add(chunk_key)
        seen_contents.add(normalized_content)

        content = raw_content
        if len(content) > max_chars_per_chunk:
            content = content[:max_chars_per_chunk].rstrip() + "..."

        chunk_facts = facts_by_chunk.get(chunk_key, [])
        entity_ids = _dedup_ordered(
            list(result.get("linked_entity_ids") or result.get("entity_ids") or [])
            + [f["source_entity_id"] for f in chunk_facts]
            + [f["target_entity_id"] for f in chunk_facts]
        )
        relationship_ids = _dedup_ordered(
            list(
                result.get("linked_relationship_ids")
                or result.get("relationship_ids")
                or []
            )
            + [f["relationship_id"] for f in chunk_facts]
        )

        sources.append(
            {
                "evidence_id": f"Evidence {len(sources) + 1}",
                "doc_id": doc_id,
                "chunk_id": chunk_id,
                "title": result.get("title") or "Unknown document",
                "source_type": result.get("source_type") or "Unknown source type",
                "rank": result.get("final_rank", result.get("rank", len(sources) + 1)),
                "retrieval_score": result.get(
                    "rrf_score",
                    result.get("score", result.get("vector_score")),
                ),
                "vector_score": result.get("vector_score"),
                "bm25_score": result.get("bm25_score"),
                "rerank_score": result.get("rerank_score"),
                "retrieval_sources": list(result.get("retrieval_sources") or []),
                "entity_ids": entity_ids,
                "relationship_ids": relationship_ids,
                "graph_fact_ids": [f["graph_fact_id"] for f in chunk_facts],
                "content": content,
            }
        )
        if len(sources) >= top_k:
            break

    # Ensure verified graph facts (or top matched relationships when no doc hits exist)
    # retain an explicit [Evidence N] citation backed by real chunk or edge provenance.
    facts_needing_evidence = [f for f in graph_facts if f["verified_fact"]]
    if not facts_needing_evidence and not sources:
        facts_needing_evidence = graph_facts[: min(top_k, 3)]

    max_sources_with_graph = max(top_k, len(sources)) + 2
    for fact in facts_needing_evidence:
        if len(sources) >= max_sources_with_graph:
            break
        key = (fact["source_doc_id"], fact["source_chunk_id"])
        if key in seen_chunk_keys:
            continue

        chunk_row = chunk_lookup.get(fact["source_chunk_id"]) if fact["source_chunk_id"] else None
        raw_text = (
            str(chunk_row.get("content") or "").strip()
            if isinstance(chunk_row, dict)
            else ""
        ) or fact["evidence"].strip()
        if not raw_text:
            continue

        normalized_text = _normalize_content(raw_text)
        if normalized_text in seen_contents:
            continue

        seen_chunk_keys.add(key)
        seen_contents.add(normalized_text)
        content = (
            raw_text[:max_chars_per_chunk].rstrip() + "..."
            if len(raw_text) > max_chars_per_chunk
            else raw_text
        )
        title = (
            str(chunk_row.get("title") or "").strip()
            if isinstance(chunk_row, dict)
            else ""
        ) or fact["source_document"] or "Knowledge Graph Provenance"
        source_type = (
            str(chunk_row.get("source_type") or "").strip()
            if isinstance(chunk_row, dict)
            else ""
        ) or "graph_evidence"

        chunk_facts = facts_by_chunk.get(key, [fact])
        sources.append(
            {
                "evidence_id": f"Evidence {len(sources) + 1}",
                "doc_id": fact["source_doc_id"] or "Unknown document ID",
                "chunk_id": fact["source_chunk_id"] or "Unknown chunk ID",
                "title": title,
                "source_type": source_type,
                "rank": len(sources) + 1,
                "retrieval_score": None,
                "vector_score": None,
                "bm25_score": None,
                "rerank_score": None,
                "retrieval_sources": ["graph_provenance"],
                "entity_ids": _dedup_ordered(
                    [f["source_entity_id"] for f in chunk_facts]
                    + [f["target_entity_id"] for f in chunk_facts]
                ),
                "relationship_ids": _dedup_ordered(
                    [f["relationship_id"] for f in chunk_facts]
                ),
                "graph_fact_ids": [f["graph_fact_id"] for f in chunk_facts],
                "content": content,
            }
        )

    evidence_by_chunk = {
        (src["doc_id"], src["chunk_id"]): src["evidence_id"] for src in sources
    }
    for fact in graph_facts:
        ev_id = evidence_by_chunk.get((fact["source_doc_id"], fact["source_chunk_id"]))
        if ev_id:
            fact["linked_evidence_id"] = ev_id

    provenance = {
        "doc_ids": _dedup_ordered(
            [s["doc_id"] for s in sources if s["doc_id"] != "Unknown document ID"]
            + [f["source_doc_id"] for f in graph_facts]
            + [str(e.get("source_doc_id") or "") for e in graph_entities]
        ),
        "chunk_ids": _dedup_ordered(
            [s["chunk_id"] for s in sources if s["chunk_id"] != "Unknown chunk ID"]
            + [f["source_chunk_id"] for f in graph_facts]
        ),
        "entity_ids": _dedup_ordered(
            [eid for s in sources for eid in s.get("entity_ids", [])]
            + [f["source_entity_id"] for f in graph_facts]
            + [f["target_entity_id"] for f in graph_facts]
            + [str(e.get("entity_id") or "") for e in graph_entities]
        ),
        "relationship_ids": _dedup_ordered(
            [rid for s in sources for rid in s.get("relationship_ids", [])]
            + [f["relationship_id"] for f in graph_facts]
        ),
    }

    citations = _build_context_citations(
        sources=sources,
        graph_facts=graph_facts,
        graph_entities=graph_entities,
        existing_citations=retrieval_result.get("citations") or [],
    )

    assessment = assess_answerability(cleaned_query, sources, graph_facts)

    diagnostics = dict(retrieval_result.get("diagnostics") or {})
    timings = dict(diagnostics.get("timings_ms") or {})
    timings["context_ms"] = round((time.perf_counter() - t_ctx0) * 1000.0, 2)
    diagnostics["timings_ms"] = timings

    return {
        "query": cleaned_query,
        "context": sources,
        "sources": sources,
        "num_sources": len(sources),
        "graph_facts": graph_facts,
        "verified_graph_facts": verified_graph_facts,
        "graph_entities": graph_entities,
        "graph_relationships": graph_relationships,
        "citations": citations,
        "provenance": provenance,
        "topics": retrieval_result.get("topics") or [],
        "answerability": assessment["status"],
        "answerability_assessment": assessment,
        "missing_aspects": assessment["missing_aspects"],
        "sufficient_evidence": assessment["sufficient_evidence"],
        "reason": assessment.get("reason", ""),
        "diagnostics": diagnostics,
    }


def _build_context_citations(
    *,
    sources: list[dict[str, Any]],
    graph_facts: list[dict[str, Any]],
    graph_entities: list[dict[str, Any]],
    existing_citations: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build synchronized citation entries tying [Evidence N] cleanly to doc/chunk/KG IDs."""
    by_key: dict[tuple[str, str], dict[str, Any]] = {}

    for src in sources:
        doc_id = str(src.get("doc_id") or "")
        chunk_id = str(src.get("chunk_id") or "")
        if doc_id == "Unknown document ID" and chunk_id == "Unknown chunk ID":
            continue
        key = (doc_id, chunk_id)
        by_key[key] = {
            "doc_id": doc_id,
            "chunk_id": chunk_id,
            "title": str(src.get("title") or ""),
            "source_type": str(src.get("source_type") or ""),
            "evidence_ids": [src["evidence_id"]],
            "entity_ids": list(src.get("entity_ids") or []),
            "relationship_ids": list(src.get("relationship_ids") or []),
            "snippet": str(src.get("content") or "")[:280],
        }

    for fact in graph_facts:
        doc_id = fact["source_doc_id"]
        chunk_id = fact["source_chunk_id"]
        if not doc_id and not chunk_id:
            continue
        key = (doc_id, chunk_id)
        if key not in by_key:
            by_key[key] = {
                "doc_id": doc_id,
                "chunk_id": chunk_id,
                "title": fact["source_document"],
                "source_type": "graph_evidence",
                "evidence_ids": (
                    [fact["linked_evidence_id"]] if fact["linked_evidence_id"] else []
                ),
                "entity_ids": [],
                "relationship_ids": [],
                "snippet": fact["evidence"][:280],
            }
        rec = by_key[key]
        for eid in (fact["source_entity_id"], fact["target_entity_id"]):
            if eid and eid not in rec["entity_ids"]:
                rec["entity_ids"].append(eid)
        if fact["relationship_id"] and fact["relationship_id"] not in rec["relationship_ids"]:
            rec["relationship_ids"].append(fact["relationship_id"])

    for cit in existing_citations:
        if not isinstance(cit, dict):
            continue
        key = (str(cit.get("doc_id") or ""), str(cit.get("chunk_id") or ""))
        if key not in by_key:
            continue
        rec = by_key[key]
        for eid in cit.get("entity_ids") or []:
            if eid and eid not in rec["entity_ids"]:
                rec["entity_ids"].append(eid)
        for rid in cit.get("relationship_ids") or []:
            if rid and rid not in rec["relationship_ids"]:
                rec["relationship_ids"].append(rid)

    for ent in graph_entities[:5]:
        doc_id = str(ent.get("source_doc_id") or "")
        eid = str(ent.get("entity_id") or "")
        if not doc_id or not eid:
            continue
        for (d_id, _), rec in by_key.items():
            if d_id == doc_id and eid not in rec["entity_ids"]:
                rec["entity_ids"].append(eid)

    return [
        {"citation_id": f"Citation {idx}", **rec}
        for idx, rec in enumerate(by_key.values(), start=1)
    ]
