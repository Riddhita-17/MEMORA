"""Profile baseline latencies of the MEMORA Ask / RAG pipeline across 10 representative queries."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

# Ensure backend root is on sys.path
BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings
from app.rag.context_builder import build_rag_context
from app.rag.generator import generate_rag_answer
from app.rag.llm_provider import GroqLLMProvider
from app.rag.prompt import build_rag_prompt
from app.rag.verifier import verify_answer
from app.retrieval.registry import RetrievalRegistry


TEST_QUERIES = [
    "Who approved the cloud migration decision?",
    "What are the security compliance requirements for GDPR?",
    "Which team owns the authentication service?",
    "What architecture decisions were made regarding microservices?",
    "What are the main risks associated with data retention?",
    "How does the hybrid search combine BM25 and vector embeddings?",
    "What is the policy for multi-tenant database isolation?",
    "Who are the designated incident responders for outage escalations?",
    "What were the quarterly financial revenue projections for Mars colonization?",
    "Tell me about the authentication security hardening implemented in Phase 6A.",
]


def run_profiling():
    settings = get_settings()
    registry = RetrievalRegistry.from_settings(settings)
    hybrid_retriever = registry.hybrid_retriever
    llm_provider = GroqLLMProvider.from_settings(settings)

    print("=" * 80)
    print("MEMORA RAG PIPELINE BASELINE PROFILING")
    print(f"LLM Configured: {llm_provider.configured}, Available: {llm_provider.available}")
    print(f"Model: {llm_provider.model}")
    print("=" * 80)

    results = []

    for idx, query in enumerate(TEST_QUERIES, start=1):
        print(f"\n[{idx}/10] Profiling Query: '{query}'")
        t_total_start = time.perf_counter()

        # 1. Query preprocessing
        t0 = time.perf_counter()
        cleaned_query = query.strip()
        t_preprocess = (time.perf_counter() - t0) * 1000.0

        # 2. Embedding + FAISS search
        t0 = time.perf_counter()
        vector_results = hybrid_retriever.vector_retriever.search(cleaned_query, top_k=15)
        t_faiss = (time.perf_counter() - t0) * 1000.0

        # 3. BM25 search
        t0 = time.perf_counter()
        bm25_results = hybrid_retriever.bm25_retriever.search(cleaned_query, top_k=15)
        t_bm25 = (time.perf_counter() - t0) * 1000.0

        # 4. Graph entity search
        t0 = time.perf_counter()
        graph_entities, _ = hybrid_retriever.kg_store.list_entities(query=cleaned_query, limit=15)
        t_graph_entities = (time.perf_counter() - t0) * 1000.0

        # 5. Graph relationship search
        t0 = time.perf_counter()
        graph_relationships, _ = hybrid_retriever.kg_store.search_relationships(query=cleaned_query, top_k=15)
        t_graph_rels = (time.perf_counter() - t0) * 1000.0

        # 6. Full context builder (including linking, fusion, reranker, and context formation)
        t0 = time.perf_counter()
        rag_context = build_rag_context(
            cleaned_query,
            hybrid_retriever=hybrid_retriever,
            vector_top_k=15,
            bm25_top_k=15,
            graph_top_k=15,
            top_k=5,
            use_reranker=True,
            include_review=False,
        )
        t_context_builder = (time.perf_counter() - t0) * 1000.0

        # Extract sub-timings from context diagnostics if present
        ctx_diag = rag_context.get("diagnostics", {}).get("timings_ms", {})
        t_reranker = ctx_diag.get("fusion_rerank_ms", 0.0)

        # 7. Prompt construction
        t0 = time.perf_counter()
        rag_prompt = build_rag_prompt(rag_context)
        t_prompt = (time.perf_counter() - t0) * 1000.0

        # 8. Groq Answer Generation (if available)
        t_gen = 0.0
        draft_answer = ""
        if llm_provider.available:
            t0 = time.perf_counter()
            try:
                draft_answer = generate_rag_answer(rag_prompt, llm_provider)
            except Exception as e:
                draft_answer = f"(generation error: {e})"
            t_gen = (time.perf_counter() - t0) * 1000.0
        else:
            draft_answer = "(Groq not configured; skipped generation)"

        # 9. Verification (if answer was generated and Groq available)
        t_ver = 0.0
        verified = False
        ver_reason = ""
        if llm_provider.available and draft_answer and not draft_answer.startswith("("):
            t0 = time.perf_counter()
            try:
                ver_res = verify_answer(draft_answer, rag_context, llm_provider)
                verified = ver_res.get("verified", False)
                ver_reason = ver_res.get("reason", "")
            except Exception as e:
                ver_reason = f"(verification error: {e})"
            t_ver = (time.perf_counter() - t0) * 1000.0

        t_total = (time.perf_counter() - t_total_start) * 1000.0

        query_record = {
            "query": query,
            "preprocess_ms": round(t_preprocess, 2),
            "faiss_embedding_ms": round(t_faiss, 2),
            "bm25_ms": round(t_bm25, 2),
            "graph_entities_ms": round(t_graph_entities, 2),
            "graph_relationships_ms": round(t_graph_rels, 2),
            "reranker_fusion_ms": round(t_reranker, 2),
            "context_builder_total_ms": round(t_context_builder, 2),
            "prompt_construction_ms": round(t_prompt, 2),
            "groq_generation_ms": round(t_gen, 2),
            "verification_ms": round(t_ver, 2),
            "total_ms": round(t_total, 2),
            "num_sources": rag_context["num_sources"],
            "num_graph_facts": len(rag_context.get("graph_facts", [])),
            "verified": verified,
            "answer_preview": draft_answer[:120] + "..." if len(draft_answer) > 120 else draft_answer,
        }
        results.append(query_record)

        print(f"  Total: {t_total:.1f}ms | FAISS: {t_faiss:.1f}ms | BM25: {t_bm25:.1f}ms | "
              f"Graph: {t_graph_rels:.1f}ms | Reranker: {t_reranker:.1f}ms | "
              f"LLM Gen: {t_gen:.1f}ms | Verifier: {t_ver:.1f}ms")

    # Summary table
    print("\n" + "=" * 80)
    print("BASELINE SUMMARY STATISTICS (Averages across 10 queries)")
    print("=" * 80)
    avg_total = sum(r["total_ms"] for r in results) / len(results)
    avg_faiss = sum(r["faiss_embedding_ms"] for r in results) / len(results)
    avg_bm25 = sum(r["bm25_ms"] for r in results) / len(results)
    avg_graph = sum(r["graph_relationships_ms"] for r in results) / len(results)
    avg_rerank = sum(r["reranker_fusion_ms"] for r in results) / len(results)
    avg_gen = sum(r["groq_generation_ms"] for r in results) / len(results)
    avg_ver = sum(r["verification_ms"] for r in results) / len(results)
    avg_prompt = sum(r["prompt_construction_ms"] for r in results) / len(results)

    print(f"Average Total Latency:        {avg_total:8.2f} ms")
    print(f"  1. FAISS & Dense Embedding:  {avg_faiss:8.2f} ms ({avg_faiss/avg_total*100:4.1f}%)")
    print(f"  2. BM25 Lexical Retrieval:   {avg_bm25:8.2f} ms ({avg_bm25/avg_total*100:4.1f}%)")
    print(f"  3. Graph Relationships:      {avg_graph:8.2f} ms ({avg_graph/avg_total*100:4.1f}%)")
    print(f"  4. Cross-Encoder Reranker:   {avg_rerank:8.2f} ms ({avg_rerank/avg_total*100:4.1f}%)")
    print(f"  5. Prompt Construction:      {avg_prompt:8.2f} ms ({avg_prompt/avg_total*100:4.1f}%)")
    print(f"  6. Groq Answer Generation:   {avg_gen:8.2f} ms ({avg_gen/avg_total*100:4.1f}%)")
    print(f"  7. Answer Verification:      {avg_ver:8.2f} ms ({avg_ver/avg_total*100:4.1f}%)")
    print("=" * 80)

    # Save to JSON artifact
    out_file = BACKEND_DIR / "scripts" / "baseline_profiling_results.json"
    out_file.write_text(json.dumps({"summary": {
        "avg_total_ms": avg_total,
        "avg_faiss_ms": avg_faiss,
        "avg_bm25_ms": avg_bm25,
        "avg_graph_ms": avg_graph,
        "avg_rerank_ms": avg_rerank,
        "avg_gen_ms": avg_gen,
        "avg_ver_ms": avg_ver,
    }, "queries": results}, indent=2), encoding="utf-8")
    print(f"Detailed baseline results written to {out_file}")


if __name__ == "__main__":
    run_profiling()
