"""Complete Phase 7 20-Query Benchmark Suite for MEMORA.

Profiles the full `/ask/stream` lifecycle across:
- 5 directly answerable queries
- 5 partially answerable queries
- 5 unsupported queries (abstentions)
- 5 complex graph-heavy queries
"""

from __future__ import annotations

import json
import os
import sys
import time
from typing import Any

# Ensure backend modules can be imported
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.config import get_settings
from app.rag.llm_provider import GroqLLMProvider
from app.retrieval.registry import RetrievalRegistry
from app.services.memora_service import stream_answer_query

QUERIES_20 = [
    # 5 Directly Answerable
    {
        "id": "Q01",
        "category": "Directly Answerable",
        "query": "What must be completed before an enterprise Private deployment upgrade begins?",
        "expected_answerability": "ANSWERABLE",
        "expected_verified": True,
    },
    {
        "id": "Q02",
        "category": "Directly Answerable",
        "query": "What are the rollback semantics and hooks for Redwood Private upgrades?",
        "expected_answerability": "ANSWERABLE",
        "expected_verified": True,
    },
    {
        "id": "Q03",
        "category": "Directly Answerable",
        "query": "What is the operator procedure for Day-2 Operations of Redwood Private upgrades?",
        "expected_answerability": "ANSWERABLE",
        "expected_verified": True,
    },
    {
        "id": "Q04",
        "category": "Directly Answerable",
        "query": "What is the maintenance window or go-live protocol for enterprise tenant cutovers?",
        "expected_answerability": "ANSWERABLE",
        "expected_verified": True,
    },
    {
        "id": "Q05",
        "category": "Directly Answerable",
        "query": "What is the go/no-go checklist required before upgrading Redwood Private?",
        "expected_answerability": "ANSWERABLE",
        "expected_verified": True,
    },
    # 5 Partially Answerable
    {
        "id": "Q06",
        "category": "Partially Answerable",
        "query": "What are the GDPR security requirements?",
        "expected_answerability": "PARTIALLY_ANSWERABLE",
        "expected_verified": True,
    },
    {
        "id": "Q07",
        "category": "Partially Answerable",
        "query": "What are the audit log retention details and backup retention periods?",
        "expected_answerability": "PARTIALLY_ANSWERABLE",
        "expected_verified": True,
    },
    {
        "id": "Q08",
        "category": "Partially Answerable",
        "query": "What are the disaster recovery RTO and RPO targets across all cloud regions?",
        "expected_answerability": "PARTIALLY_ANSWERABLE",
        "expected_verified": True,
    },
    {
        "id": "Q09",
        "category": "Partially Answerable",
        "query": "How are SLA credits calculated for partial system outages?",
        "expected_answerability": "PARTIALLY_ANSWERABLE",
        "expected_verified": True,
    },
    {
        "id": "Q10",
        "category": "Partially Answerable",
        "query": "What are the customer notification requirements for unannounced emergency rollouts?",
        "expected_answerability": "PARTIALLY_ANSWERABLE",
        "expected_verified": True,
    },
    # 5 Unsupported (Abstentions)
    {
        "id": "Q11",
        "category": "Unsupported (Abstention)",
        "query": "Who approved the cloud migration?",
        "expected_answerability": "NOT_ANSWERABLE",
        "expected_verified": False,
    },
    {
        "id": "Q12",
        "category": "Unsupported (Abstention)",
        "query": "What are the AWS billing costs for Redwood's internal infrastructure?",
        "expected_answerability": "NOT_ANSWERABLE",
        "expected_verified": False,
    },
    {
        "id": "Q13",
        "category": "Unsupported (Abstention)",
        "query": "What is the CEO's personal phone number?",
        "expected_answerability": "NOT_ANSWERABLE",
        "expected_verified": False,
    },
    {
        "id": "Q14",
        "category": "Unsupported (Abstention)",
        "query": "What is the admin password for the production Kubernetes cluster?",
        "expected_answerability": "NOT_ANSWERABLE",
        "expected_verified": False,
    },
    {
        "id": "Q15",
        "category": "Unsupported (Abstention)",
        "query": "What is the secret launch code for Project Mars?",
        "expected_answerability": "NOT_ANSWERABLE",
        "expected_verified": False,
    },
    # 5 Graph-Heavy
    {
        "id": "Q16",
        "category": "Graph-Heavy",
        "query": "Which entities are connected to Redwood Private upgrade rollback?",
        "expected_answerability": "ANSWERABLE",
        "expected_verified": True,
    },
    {
        "id": "Q17",
        "category": "Graph-Heavy",
        "query": "Who reviews customer communications for model rollouts?",
        "expected_answerability": "ANSWERABLE",
        "expected_verified": True,
    },
    {
        "id": "Q18",
        "category": "Graph-Heavy",
        "query": "What documents govern jurisdictional hosting exploration?",
        "expected_answerability": "ANSWERABLE",
        "expected_verified": True,
    },
    {
        "id": "Q19",
        "category": "Graph-Heavy",
        "query": "What happens when an Okta issuer domain swap occurs?",
        "expected_answerability": "ANSWERABLE",
        "expected_verified": True,
    },
    {
        "id": "Q20",
        "category": "Graph-Heavy",
        "query": "What hooks are used by the installer and Helm charts during rollback?",
        "expected_answerability": "ANSWERABLE",
        "expected_verified": True,
    },
]


def run_benchmark() -> dict[str, Any]:
    settings = get_settings()
    registry = RetrievalRegistry.from_settings(settings)
    provider = GroqLLMProvider(api_key=settings.groq_api_key, model=settings.groq_model)

    print("================================================================================")
    print("MEMORA PHASE 7 DEEP LATENCY & ANSWER QUALITY BENCHMARK (20 QUERIES)")
    print(f"Model: {settings.groq_model} | FAISS: {registry.vector_retriever.available} | BM25: {registry.bm25_retriever.available}")
    print("================================================================================\n")

    results_table: list[dict[str, Any]] = []

    for item in QUERIES_20:
        qid = item["id"]
        cat = item["category"]
        query = item["query"]
        exp_ans = item["expected_answerability"]
        exp_ver = item["expected_verified"]

        t_start = time.perf_counter()
        t_meta: float | None = None
        t_first_token: float | None = None
        t_last_token: float | None = None
        t_ver: float | None = None
        t_done: float | None = None

        tokens_count = 0
        final_payload: dict[str, Any] = {}
        ver_event: dict[str, Any] = {}
        meta_event: dict[str, Any] = {}

        try:
            for event in stream_answer_query(
                query,
                hybrid_retriever=registry.hybrid_retriever,
                llm_provider=provider,
                enable_cache=False,
            ):
                ev_name = event.get("event")
                now = time.perf_counter()
                if ev_name == "metadata":
                    t_meta = (now - t_start) * 1000.0
                    meta_event = event.get("data") or {}
                elif ev_name == "token":
                    tokens_count += 1
                    if t_first_token is None:
                        t_first_token = (now - t_start) * 1000.0
                    t_last_token = (now - t_start) * 1000.0
                elif ev_name == "verification":
                    t_ver = (now - t_start) * 1000.0
                    ver_event = event.get("data") or {}
                elif ev_name == "done":
                    t_done = (now - t_start) * 1000.0
                    final_payload = event.get("data") or {}
        except Exception as exc:
            print(f"[{qid}] ERROR: {exc}")

        total_ms = t_done or ((time.perf_counter() - t_start) * 1000.0)
        ttft_ms = t_first_token or 0.0
        retrieval_ms = (final_payload.get("diagnostics") or {}).get("timings_ms", {}).get("retrieval_total_ms") or (t_meta or 0.0)
        gen_ms = (final_payload.get("diagnostics") or {}).get("timings_ms", {}).get("generation_ms") or ((t_last_token or 0.0) - (t_first_token or 0.0))
        ver_ms = (final_payload.get("diagnostics") or {}).get("timings_ms", {}).get("verification_ms") or ((t_done or 0.0) - (t_last_token or 0.0))

        actual_ans = final_payload.get("answerability") or meta_event.get("answerability", "UNKNOWN")
        actual_ver = bool(final_payload.get("verified"))
        actual_conf = final_payload.get("verification_confidence", "LOW")

        is_abstention_correct = (actual_ans == "NOT_ANSWERABLE" and not actual_ver) if exp_ans == "NOT_ANSWERABLE" else True
        is_answerability_match = (actual_ans == exp_ans)
        has_citations = any(c in str(final_payload.get("answer", "")) for c in ("[Evidence", "[Graph Fact"))

        row = {
            "id": qid,
            "category": cat,
            "query": query,
            "ttft_ms": round(ttft_ms, 1),
            "retrieval_ms": round(retrieval_ms, 1),
            "generation_ms": round(max(gen_ms, 0.0), 1),
            "verification_ms": round(max(ver_ms, 0.0), 1),
            "total_ms": round(total_ms, 1),
            "tokens": tokens_count,
            "answerability": actual_ans,
            "answerability_match": is_answerability_match,
            "verified": actual_ver,
            "confidence": actual_conf,
            "abstention_correct": is_abstention_correct,
            "has_citations": has_citations,
            "answer_preview": str(final_payload.get("answer", ""))[:120].replace("\n", " "),
        }
        results_table.append(row)

        status_flag = "PASS" if is_answerability_match and is_abstention_correct else "REVIEW"
        print(
            f"[{qid}] {status_flag:6} | {cat:22} | TTFT: {str(row['ttft_ms']) + 'ms':8} | "
            f"Total: {str(row['total_ms']) + 'ms':9} | Ans: {actual_ans:18} | Ver: {str(actual_ver):5} ({actual_conf})"
        )

        # Rate limit breathing window between queries (protect 8,000 TPM limit)
        if tokens_count > 0:
            time.sleep(11.0)
        else:
            time.sleep(0.5)

    # Compute aggregates
    all_totals = [r["total_ms"] for r in results_table]
    all_ttfts = [r["ttft_ms"] for r in results_table if r["ttft_ms"] > 0]
    all_retrievals = [r["retrieval_ms"] for r in results_table]

    all_totals_sorted = sorted(all_totals)
    all_ttfts_sorted = sorted(all_ttfts)

    def _median(arr: list[float]) -> float:
        if not arr:
            return 0.0
        n = len(arr)
        mid = n // 2
        return arr[mid] if n % 2 != 0 else (arr[mid - 1] + arr[mid]) / 2.0

    def _p95(arr: list[float]) -> float:
        if not arr:
            return 0.0
        idx = int(0.95 * len(arr))
        return arr[min(idx, len(arr) - 1)]

    summary = {
        "num_queries": len(results_table),
        "median_total_ms": round(_median(all_totals_sorted), 1),
        "p95_total_ms": round(_p95(all_totals_sorted), 1),
        "median_ttft_ms": round(_median(all_ttfts_sorted), 1),
        "p95_ttft_ms": round(_p95(all_ttfts_sorted), 1),
        "mean_retrieval_ms": round(sum(all_retrievals) / len(all_retrievals), 1) if all_retrievals else 0.0,
        "answerability_accuracy": round(sum(1 for r in results_table if r["answerability_match"]) / len(results_table) * 100, 1),
        "correct_abstention_rate": round(sum(1 for r in results_table if r["category"] == "Unsupported (Abstention)" and r["abstention_correct"]) / 5 * 100, 1),
        "verification_rate_answerable": round(sum(1 for r in results_table if r["category"] in ("Directly Answerable", "Graph-Heavy") and r["verified"]) / 10 * 100, 1),
        "verification_rate_partially_answerable": round(sum(1 for r in results_table if r["category"] == "Partially Answerable" and r["verified"]) / 5 * 100, 1),
        "verification_rate_overall": round(sum(1 for r in results_table if r["verified"]) / 15 * 100, 1),
    }

    print("\n================================================================================")
    print("PHASE 7 BENCHMARK SUMMARY STATISTICS")
    print("================================================================================")
    print(f"Total Queries Evaluated:    {summary['num_queries']}")
    print(f"Median TTFT (First Token):  {summary['median_ttft_ms']} ms")
    print(f"P95 TTFT (First Token):     {summary['p95_ttft_ms']} ms")
    print(f"Median Complete Latency:    {summary['median_total_ms']} ms")
    print(f"P95 Complete Latency:       {summary['p95_total_ms']} ms")
    print(f"Mean Hybrid Retrieval Time: {summary['mean_retrieval_ms']} ms")
    print(f"Answerability Accuracy:     {summary['answerability_accuracy']}%")
    print(f"Correct Abstention Rate:    {summary['correct_abstention_rate']}%")
    print(f"Verification Success Rate (Answerable): {summary['verification_rate_answerable']}%")
    print(f"Verification Success Rate (Partially):  {summary['verification_rate_partially_answerable']}%")
    print(f"Verification Success Rate (Overall):    {summary['verification_rate_overall']}%")
    print("================================================================================\n")

    out_file = os.path.join(os.path.dirname(__file__), "..", "tests", "phase7_benchmark_results.json")
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "results": results_table}, f, indent=2)
    print(f"Saved benchmark results to {out_file}")

    return {"summary": summary, "results": results_table}


if __name__ == "__main__":
    run_benchmark()
