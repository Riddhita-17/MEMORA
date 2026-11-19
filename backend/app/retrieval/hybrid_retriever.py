"""Unified Hybrid Retrieval combining FAISS vector search, BM25, Cross-Encoder, and KG."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import re
import time
from typing import Any

from app.retrieval.bm25_retriever import BM25Retriever
from app.retrieval.graph_store import KnowledgeGraphStore
from app.retrieval.reranker import CrossEncoderReranker
from app.retrieval.text_matching import (
    detect_question_topics,
    get_verified_relationships,
    link_graph_to_documents,
)
from app.retrieval.vector_retriever import FaissVectorRetriever

_RETRIEVAL_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="memora-retrieval")


def _normalize_content(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


class HybridRetriever:
    """Combines vector, BM25 lexical, Knowledge Graph, and Cross-Encoder reranking."""

    def __init__(
        self,
        *,
        vector_retriever: FaissVectorRetriever,
        bm25_retriever: BM25Retriever,
        reranker: CrossEncoderReranker,
        kg_store: KnowledgeGraphStore,
        chunk_lookup: dict[str, dict[str, Any]],
    ) -> None:
        self.vector_retriever = vector_retriever
        self.bm25_retriever = bm25_retriever
        self.reranker = reranker
        self.kg_store = kg_store
        self.chunk_lookup = chunk_lookup

    def search(
        self,
        query: str,
        *,
        vector_top_k: int = 25,
        bm25_top_k: int = 25,
        graph_top_k: int = 15,
        top_k: int = 10,
        use_reranker: bool = True,
        include_review: bool = False,
        include_expanded: bool = False,
        company_id: int | str | None = None,
        rrf_k: int = 60,
    ) -> dict[str, Any]:
        """Run unified hybrid retrieval while preserving IDs and source citations."""
        cleaned_query = (query or "").strip()
        if not cleaned_query:
            raise ValueError("Query cannot be empty.")

        t_total0 = time.perf_counter()

        t_q0 = time.perf_counter()
        topics = sorted(detect_question_topics(cleaned_query))
        q_proc_ms = (time.perf_counter() - t_q0) * 1000.0

        def _timed_vector() -> tuple[list[dict[str, Any]], float]:
            t0 = time.perf_counter()
            res = self.vector_retriever.search(
                cleaned_query,
                top_k=vector_top_k,
                company_id=company_id,
            )
            return res, (time.perf_counter() - t0) * 1000.0

        def _timed_bm25() -> tuple[list[dict[str, Any]], float]:
            t0 = time.perf_counter()
            res = self.bm25_retriever.search(
                cleaned_query,
                top_k=bm25_top_k,
                company_id=company_id,
            )
            return res, (time.perf_counter() - t0) * 1000.0

        def _timed_entities() -> tuple[tuple[list[dict[str, Any]], str], float]:
            t0 = time.perf_counter()
            res = self.kg_store.list_entities(
                query=cleaned_query,
                include_review=include_review,
                include_expanded=include_expanded,
                limit=graph_top_k,
                company_id=company_id,
            )
            return res, (time.perf_counter() - t0) * 1000.0

        def _timed_rels() -> tuple[tuple[list[dict[str, Any]], str], float]:
            t0 = time.perf_counter()
            res = self.kg_store.search_relationships(
                query=cleaned_query,
                include_review=include_review,
                include_expanded=include_expanded,
                top_k=graph_top_k,
                company_id=company_id,
            )
            return res, (time.perf_counter() - t0) * 1000.0

        # Concurrently execute vector search, BM25, and Knowledge Graph retrieval.
        vector_future = _RETRIEVAL_EXECUTOR.submit(_timed_vector)
        bm25_future = _RETRIEVAL_EXECUTOR.submit(_timed_bm25)
        ent_future = _RETRIEVAL_EXECUTOR.submit(_timed_entities)
        rel_future = _RETRIEVAL_EXECUTOR.submit(_timed_rels)

        vector_results, faiss_ms = vector_future.result()
        bm25_results, bm25_ms = bm25_future.result()
        (graph_entities, entities_backend), graph_ent_ms = ent_future.result()
        (graph_relationships, rel_backend), graph_rel_ms = rel_future.result()

        t_link0 = time.perf_counter()
        linked_results = link_graph_to_documents(
            cleaned_query,
            graph_relationships,
            vector_results,
            self.chunk_lookup,
            company_id=company_id,
        )
        verified_graph_facts = get_verified_relationships(
            cleaned_query,
            linked_results,
            top_k=min(top_k, graph_top_k),
        )
        graph_link_ms = (time.perf_counter() - t_link0) * 1000.0

        t_fusion0 = time.perf_counter()
        fused_candidates = self._fuse_candidates(
            vector_results=vector_results,
            bm25_results=bm25_results,
            graph_relationships=graph_relationships,
            verified_graph_facts=verified_graph_facts,
            rrf_k=rrf_k,
            company_id=company_id,
        )

        rerank_pool = fused_candidates[: max(top_k * 2, 10)]
        final_results, reranked_applied = self.reranker.rerank(
            cleaned_query,
            rerank_pool,
            top_k=top_k,
            enabled=use_reranker,
        )

        for idx, item in enumerate(final_results, start=1):
            item["evidence_id"] = f"Evidence {idx}"

        citations = self._build_citations(
            final_results=final_results,
            verified_graph_facts=verified_graph_facts,
            graph_relationships=graph_relationships,
            graph_entities=graph_entities,
            company_id=company_id,
        )
        fusion_rerank_ms = (time.perf_counter() - t_fusion0) * 1000.0
        total_retrieval_ms = (time.perf_counter() - t_total0) * 1000.0

        return {
            "query": cleaned_query,
            "topics": topics,
            "results": final_results,
            "vector_results": vector_results,
            "bm25_results": bm25_results,
            "graph_entities": graph_entities,
            "graph_relationships": graph_relationships,
            "verified_graph_facts": verified_graph_facts,
            "citations": citations,
            "diagnostics": {
                "graph_backend": rel_backend or entities_backend,
                "faiss_available": self.vector_retriever.available,
                "bm25_available": self.bm25_retriever.available,
                "reranker_available": self.reranker.available,
                "reranked_applied": reranked_applied,
                "include_review": include_review,
                "timings_ms": {
                    "question_processing_ms": round(q_proc_ms, 2),
                    "faiss_ms": round(faiss_ms, 2),
                    "bm25_ms": round(bm25_ms, 2),
                    "graph_ms": round(
                        max(graph_ent_ms, graph_rel_ms) + graph_link_ms,
                        2,
                    ),
                    "graph_link_ms": round(graph_link_ms, 2),
                    "fusion_rerank_ms": round(fusion_rerank_ms, 2),
                    "retrieval_total_ms": round(total_retrieval_ms, 2),
                },
                "counts": {
                    "vector_hits": len(vector_results),
                    "bm25_hits": len(bm25_results),
                    "fused_candidates": len(fused_candidates),
                    "final_results": len(final_results),
                    "graph_entities": len(graph_entities),
                    "graph_relationships": len(graph_relationships),
                    "verified_graph_facts": len(verified_graph_facts),
                    "citations": len(citations),
                },
            },
        }

    def _fuse_candidates(
        self,
        *,
        vector_results: list[dict[str, Any]],
        bm25_results: list[dict[str, Any]],
        graph_relationships: list[dict[str, Any]],
        verified_graph_facts: list[dict[str, Any]],
        rrf_k: int,
        company_id: int | str | None = None,
    ) -> list[dict[str, Any]]:
        merged: dict[tuple[str, str], dict[str, Any]] = {}

        def _ensure_entry(chunk_row: dict[str, Any]) -> dict[str, Any]:
            doc_id = str(chunk_row.get("doc_id") or "")
            chunk_id = str(chunk_row.get("chunk_id") or "")
            key = (doc_id, chunk_id)
            if key not in merged:
                merged[key] = {
                    "chunk_id": chunk_id,
                    "doc_id": doc_id,
                    "title": str(chunk_row.get("title") or ""),
                    "source_type": str(chunk_row.get("source_type") or ""),
                    "chunk_index": int(chunk_row.get("chunk_index") or 0),
                    "content": str(chunk_row.get("content") or ""),
                    "company_id": chunk_row.get("company_id"),
                    "vector_rank": None,
                    "vector_score": None,
                    "bm25_rank": None,
                    "bm25_score": None,
                    "rrf_score": 0.0,
                    "retrieval_sources": [],
                    "linked_relationship_ids": [],
                    "linked_entity_ids": [],
                }
            return merged[key]

        for hit in vector_results:
            entry = _ensure_entry(hit)
            rank = int(hit["rank"])
            entry["vector_rank"] = rank
            entry["vector_score"] = float(hit["score"])
            # Boost company-specific uploaded documents when tenant is specified
            weight = 2.2 if company_id is not None and str(entry.get("company_id")) == str(company_id) else 1.0
            entry["rrf_score"] += weight / (rrf_k + rank)
            if "faiss" not in entry["retrieval_sources"]:
                entry["retrieval_sources"].append("faiss")

        for hit in bm25_results:
            entry = _ensure_entry(hit)
            rank = int(hit["rank"])
            entry["bm25_rank"] = rank
            entry["bm25_score"] = float(hit["bm25_score"])
            # Boost company-specific uploaded documents when tenant is specified
            weight = 2.2 if company_id is not None and str(entry.get("company_id")) == str(company_id) else 1.0
            entry["rrf_score"] += weight / (rrf_k + rank)
            if "bm25" not in entry["retrieval_sources"]:
                entry["retrieval_sources"].append("bm25")

        # Link verified graph facts (and top matched relationships) back to provenance chunks
        graph_links = verified_graph_facts if verified_graph_facts else graph_relationships[:5]
        for g_rank, rel in enumerate(graph_links, start=1):
            src_chunk_id = str(rel.get("source_chunk_id") or "").strip()
            if not src_chunk_id or src_chunk_id not in self.chunk_lookup:
                continue
            chunk_row = self.chunk_lookup[src_chunk_id]
            # Strict tenant isolation on linked graph chunk
            c_id = chunk_row.get("company_id")
            if c_id is not None and str(c_id) != str(company_id):
                continue
            rel_doc_id = str(rel.get("source_doc_id") or "").strip()
            if rel_doc_id and str(chunk_row.get("doc_id") or "").strip() != rel_doc_id:
                continue

            entry = _ensure_entry(chunk_row)
            if "graph_provenance" not in entry["retrieval_sources"]:
                entry["retrieval_sources"].append("graph_provenance")
                weight = 1.5 if rel in verified_graph_facts else 0.75
                entry["rrf_score"] += weight / (rrf_k + g_rank)

            rel_id = str(rel.get("relationship_id") or "")
            ent_id = str(rel.get("source_entity_id") or "")
            if rel_id and rel_id not in entry["linked_relationship_ids"]:
                entry["linked_relationship_ids"].append(rel_id)
            if ent_id and ent_id not in entry["linked_entity_ids"]:
                entry["linked_entity_ids"].append(ent_id)

        candidates = sorted(
            merged.values(),
            key=lambda item: (
                item["rrf_score"],
                item["vector_score"] or 0.0,
                item["bm25_score"] or 0.0,
            ),
            reverse=True,
        )

        # Deduplicate identical text across duplicate doc copies
        deduped: list[dict[str, Any]] = []
        seen_text: set[str] = set()
        for item in candidates:
            norm = _normalize_content(item["content"])
            if not norm or norm in seen_text:
                continue
            seen_text.add(norm)
            item["rrf_score"] = round(float(item["rrf_score"]), 6)
            item["rank"] = len(deduped) + 1
            deduped.append(item)

        return deduped

    @staticmethod
    def _build_citations(
        *,
        final_results: list[dict[str, Any]],
        verified_graph_facts: list[dict[str, Any]],
        graph_relationships: list[dict[str, Any]],
        graph_entities: list[dict[str, Any]],
        company_id: int | str | None = None,
    ) -> list[dict[str, Any]]:
        by_key: dict[tuple[str, str], dict[str, Any]] = {}

        for item in final_results:
            key = (item["doc_id"], item["chunk_id"])
            by_key[key] = {
                "doc_id": item["doc_id"],
                "chunk_id": item["chunk_id"],
                "title": item["title"],
                "source_type": item["source_type"],
                "evidence_ids": [item["evidence_id"]],
                "entity_ids": list(item.get("linked_entity_ids") or []),
                "relationship_ids": list(item.get("linked_relationship_ids") or []),
                "snippet": item["content"][:280],
            }

        for rel in verified_graph_facts or graph_relationships[:5]:
            rel_company = rel.get("company_id")
            if rel_company is not None and str(rel_company) != str(company_id):
                continue
            doc_id = str(rel.get("source_doc_id") or "")
            chunk_id = str(rel.get("source_chunk_id") or "")
            if not doc_id and not chunk_id:
                continue
            key = (doc_id, chunk_id)
            if key not in by_key:
                by_key[key] = {
                    "doc_id": doc_id,
                    "chunk_id": chunk_id,
                    "title": str(rel.get("title") or rel.get("source_document") or ""),
                    "source_type": "graph_evidence",
                    "evidence_ids": [],
                    "entity_ids": [],
                    "relationship_ids": [],
                    "snippet": str(rel.get("evidence") or "")[:280],
                }
            rec = by_key[key]
            ent_id = str(rel.get("source_entity_id") or "")
            rel_id = str(rel.get("relationship_id") or "")
            if ent_id and ent_id not in rec["entity_ids"]:
                rec["entity_ids"].append(ent_id)
            if rel_id and rel_id not in rec["relationship_ids"]:
                rec["relationship_ids"].append(rel_id)

        for ent in graph_entities[:5]:
            doc_id = str(ent.get("source_doc_id") or "")
            if not doc_id:
                continue
            matching = [rec for (d_id, _), rec in by_key.items() if d_id == doc_id]
            if matching:
                for rec in matching:
                    if ent["entity_id"] not in rec["entity_ids"]:
                        rec["entity_ids"].append(ent["entity_id"])
            else:
                by_key[(doc_id, "")] = {
                    "doc_id": doc_id,
                    "chunk_id": "",
                    "title": str(ent.get("source_document") or ""),
                    "source_type": "graph_entity_source",
                    "evidence_ids": [],
                    "entity_ids": [ent["entity_id"]],
                    "relationship_ids": [],
                    "snippet": f"{ent['canonical_name']} ({ent['entity_type']})",
                }

        citations: list[dict[str, Any]] = []
        for idx, rec in enumerate(by_key.values(), start=1):
            citations.append({"citation_id": f"Citation {idx}", **rec})
        return citations
