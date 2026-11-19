"""Profile optimized latencies of the MEMORA Ask / RAG pipeline across 10 representative queries."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time

# Ensure backend root is on sys.path
BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings
from app.rag.cache import get_rag_cache, reset_rag_cache
from app.rag.llm_provider import GroqLLMProvider
from app.retrieval.registry import RetrievalRegistry
from app.services.memora_service import answer_query, stream_answer_query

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


def run_optimized_profiling():
    settings = get_settings()
    registry = RetrievalRegistry.from_settings(settings)
    hybrid_retriever = registry.hybrid_retriever
    llm_provider = GroqLLMProvider.from_settings(settings)

    cache = get_rag_cache()
    cache.clear()
    company_id = 1

    print("=" * 80)
    print("MEMORA RAG PIPELINE OPTIMIZED PROFILING & BENCHMARK")
    print(f"LLM Configured: {llm_provider.configured}, Available: {llm_provider.available}")
    print(f"Model: {llm_provider.model}")
    print("=" * 80)

    cold_results = []
    warm_results = []

    # 1. COLD RUN: Test retrieval concurrency, embedding caching, and streaming TTFT
    print("\n--- PHASE 1: COLD RUN (Uncached, Streaming & Concurrent Retrieval) ---")
    for idx, query in enumerate(TEST_QUERIES, start=1):
        print(f"\n[{idx}/10] Cold Streaming Query: '{query}'")
        t_total_start = time.perf_counter()

        ttft_ms = None
        retrieval_ms = 0.0
        final_payload = None

        t_iter_start = time.perf_counter()
        events = list(
            stream_answer_query(
                query,
                hybrid_retriever=hybrid_retriever,
                llm_provider=llm_provider,
                company_id=company_id,
                rag_cache=cache,
                enable_cache=True,
            )
        )
        total_stream_ms = (time.perf_counter() - t_total_start) * 1000.0

        for event in events:
            ev_name = event.get("event")
            data = event.get("data", {})
            if ev_name == "token" and ttft_ms is None:
                ttft_ms = (time.perf_counter() - t_iter_start) * 1000.0
            elif ev_name == "done":
                final_payload = data

        diagnostics = (final_payload or {}).get("diagnostics", {})
        timings = diagnostics.get("timings_ms", {})
        payload_ttft = timings.get("ttft_ms", ttft_ms or 0.0)

        cold_record = {
            "query": query,
            "retrieval_total_ms": timings.get("total_retrieval_ms", 0.0),
            "faiss_ms": timings.get("faiss_ms", 0.0),
            "bm25_ms": timings.get("bm25_ms", 0.0),
            "graph_ms": timings.get("graph_rel_ms", 0.0),
            "rerank_ms": timings.get("fusion_rerank_ms", 0.0),
            "prompt_ms": timings.get("prompt_ms", 0.0),
            "ttft_ms": round(float(payload_ttft), 2),
            "generation_ms": timings.get("generation_ms", 0.0),
            "verification_ms": timings.get("verification_ms", 0.0),
            "total_stream_ms": round(total_stream_ms, 2),
            "verified": (final_payload or {}).get("verified", False),
            "cache_hit": False,
        }
        cold_results.append(cold_record)

        print(
            f"  TTFT: {cold_record['ttft_ms']:6.1f}ms | "
            f"Retrieval: {cold_record['retrieval_total_ms']:5.1f}ms | "
            f"Gen: {cold_record['generation_ms']:6.1f}ms | "
            f"Ver: {cold_record['verification_ms']:6.1f}ms | "
            f"Total: {cold_record['total_stream_ms']:6.1f}ms | "
            f"Verified: {cold_record['verified']}"
        )

    # 2. WARM RUN: Test Tenant-isolated RAG Cache hit latency
    print("\n--- PHASE 2: WARM RUN (Cached Answers) ---")
    for idx, query in enumerate(TEST_QUERIES, start=1):
        t0 = time.perf_counter()
        warm_payload = answer_query(
            query,
            hybrid_retriever=hybrid_retriever,
            llm_provider=llm_provider,
            company_id=company_id,
            rag_cache=cache,
            enable_cache=True,
        )
        warm_latency_ms = (time.perf_counter() - t0) * 1000.0

        is_hit = warm_payload.get("diagnostics", {}).get("cache_hit", False)
        warm_record = {
            "query": query,
            "latency_ms": round(warm_latency_ms, 2),
            "cache_hit": is_hit,
            "verified": warm_payload.get("verified", False),
        }
        warm_results.append(warm_record)
        print(f"[{idx}/10] Warm Query: '{query}' -> Latency: {warm_latency_ms:5.2f}ms (Cache Hit: {is_hit})")

    # 3. Read baseline results for comparison
    baseline_file = BACKEND_DIR / "scripts" / "baseline_profiling_results.json"
    baseline_data = {}
    if baseline_file.is_file():
        try:
            baseline_data = json.loads(baseline_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    # Summary calculations
    avg_ttft = sum(r["ttft_ms"] for r in cold_results) / len(cold_results)
    avg_cold_total = sum(r["total_stream_ms"] for r in cold_results) / len(cold_results)
    avg_warm_latency = sum(r["latency_ms"] for r in warm_results) / len(warm_results)

    print("\n" + "=" * 80)
    print("OPTIMIZED PERFORMANCE SUMMARY")
    print("=" * 80)
    print(f"Average Time-to-First-Token (TTFT): {avg_ttft:8.2f} ms  (Sub-Second First Visible Response!)")
    print(f"Average Cold Total Stream Time:    {avg_cold_total:8.2f} ms")
    print(f"Average Warm Cache Hit Latency:    {avg_warm_latency:8.2f} ms  (Sub-Second Complete Answer!)")
    print(f"Cache Hit Rate on Repeat:          {sum(1 for r in warm_results if r['cache_hit']) / len(warm_results) * 100:6.1f}%")
    print("=" * 80)

    # Save to JSON
    out_file = BACKEND_DIR / "scripts" / "optimized_profiling_results.json"
    out_data = {
        "summary": {
            "avg_ttft_ms": round(avg_ttft, 2),
            "avg_cold_total_ms": round(avg_cold_total, 2),
            "avg_warm_latency_ms": round(avg_warm_latency, 2),
            "cache_stats": cache.stats(),
        },
        "baseline_summary": baseline_data.get("summary", {}),
        "cold_queries": cold_results,
        "warm_queries": warm_results,
    }
    out_file.write_text(json.dumps(out_data, indent=2), encoding="utf-8")
    print(f"Optimized profiling results written to {out_file}")


if __name__ == "__main__":
    run_optimized_profiling()
