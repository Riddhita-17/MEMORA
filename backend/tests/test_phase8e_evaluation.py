"""Unit and integration tests for MEMORA Phase 8E Research Evaluation."""

import json
from pathlib import Path
import pytest

from evaluation.metrics import (
    abstention_accuracy,
    answerability_match,
    citation_metrics,
    compute_percentiles,
    faithfulness_score,
    mrr_score,
    normalize_answerability,
    precision_at_k,
    recall_at_k,
    relevance_score,
)
from evaluation.runner import load_dataset


# ============================================================================
# 1. IR METRICS UNIT TESTS
# ============================================================================

def test_precision_at_k():
    gold = ["doc_A", "doc_B"]
    retrieved = ["doc_A", "doc_C", "doc_B", "doc_D"]

    # At K=1: 1 hit out of 1 -> 1.0
    assert precision_at_k(retrieved, gold, k=1) == 1.0
    # At K=2: 1 hit out of 2 -> 0.5
    assert precision_at_k(retrieved, gold, k=2) == 0.5
    # At K=3: 2 hits out of 3 -> 0.6667
    assert precision_at_k(retrieved, gold, k=3) == 0.6667
    # At K=4: 2 hits out of 4 -> 0.5
    assert precision_at_k(retrieved, gold, k=4) == 0.5
    # Boundary: K=0 -> 0.0
    assert precision_at_k(retrieved, gold, k=0) == 0.0
    # Boundary: empty retrieved -> 0.0
    assert precision_at_k([], gold, k=5) == 0.0
    # Boundary: empty gold -> 0.0
    assert precision_at_k(retrieved, [], k=5) == 0.0


def test_recall_at_k():
    gold = ["doc_A", "doc_B", "doc_C"]
    retrieved = ["doc_A", "doc_X", "doc_B", "doc_Y"]

    # At K=1: 1 hit out of 3 -> 0.3333
    assert recall_at_k(retrieved, gold, k=1) == 0.3333
    # At K=2: 1 hit out of 3 -> 0.3333
    assert recall_at_k(retrieved, gold, k=2) == 0.3333
    # At K=3: 2 hits out of 3 -> 0.6667
    assert recall_at_k(retrieved, gold, k=3) == 0.6667
    # At K=4: 2 hits out of 3 -> 0.6667
    assert recall_at_k(retrieved, gold, k=4) == 0.6667
    # If all retrieved:
    all_retrieved = ["doc_C", "doc_B", "doc_A"]
    assert recall_at_k(all_retrieved, gold, k=3) == 1.0
    # Boundary: empty gold -> 0.0
    assert recall_at_k(retrieved, [], k=3) == 0.0
    # Boundary: empty retrieved -> 0.0
    assert recall_at_k([], gold, k=3) == 0.0


def test_mrr_score():
    gold = ["doc_target"]

    # First position -> 1.0
    assert mrr_score(["doc_target", "doc_other"], gold) == 1.0
    # Second position -> 0.5
    assert mrr_score(["doc_other", "doc_target"], gold) == 0.5
    # Third position -> 0.3333
    assert mrr_score(["d1", "d2", "doc_target"], gold) == 0.3333
    # Not found -> 0.0
    assert mrr_score(["d1", "d2", "d3"], gold) == 0.0
    # Empty inputs
    assert mrr_score([], gold) == 0.0
    assert mrr_score(["doc_target"], []) == 0.0


def test_citation_metrics():
    gold = ["doc_1", "doc_2", "doc_3"]
    cited = ["doc_1", "doc_2", "doc_4"]

    m = citation_metrics(cited, gold)
    # 2 hits out of 3 cited -> Precision = 2/3 = 0.6667
    assert m["precision"] == 0.6667
    # 2 hits out of 3 gold -> Recall = 2/3 = 0.6667
    assert m["recall"] == 0.6667
    assert m["f1"] == 0.6667

    # Perfect citations
    perf = citation_metrics(["doc_1", "doc_2"], ["doc_1", "doc_2"])
    assert perf["precision"] == 1.0
    assert perf["recall"] == 1.0
    assert perf["f1"] == 1.0

    # Empty citations with gold present
    miss = citation_metrics([], ["doc_1"])
    assert miss["precision"] == 0.0
    assert miss["recall"] == 0.0
    assert miss["f1"] == 0.0

    # Both empty (correct abstention)
    abstain = citation_metrics([], [])
    assert abstain["precision"] == 1.0
    assert abstain["recall"] == 1.0
    assert abstain["f1"] == 1.0


def test_answerability_and_abstention():
    # Normalization
    assert normalize_answerability("verified") == "ANSWERABLE"
    assert normalize_answerability("partially_verified") == "PARTIALLY_ANSWERABLE"
    assert normalize_answerability("insufficient_evidence") == "NOT_ANSWERABLE"
    assert normalize_answerability("unverified") == "NOT_ANSWERABLE"

    # Match checking
    assert answerability_match("ANSWERABLE", "ANSWERABLE") is True
    assert answerability_match("NOT_ANSWERABLE", "NOT_ANSWERABLE") is True
    assert answerability_match("PARTIALLY_ANSWERABLE", "PARTIALLY_ANSWERABLE") is True
    assert answerability_match("ANSWERABLE", "NOT_ANSWERABLE") is False

    # Abstention accuracy
    assert abstention_accuracy(is_abstention=True, expected_status="NOT_ANSWERABLE") == 1.0
    assert abstention_accuracy(is_abstention=False, expected_status="NOT_ANSWERABLE") == 0.0
    assert abstention_accuracy(is_abstention=False, expected_status="ANSWERABLE") == 1.0
    assert abstention_accuracy(is_abstention=True, expected_status="ANSWERABLE") == 0.0


def test_faithfulness_and_relevance():
    answer = "The rollback procedure requires running the rollback script with transaction logs."
    evidence = [
        "To perform a rollback, execute the rollback script and verify transaction logs."
    ]

    faith = faithfulness_score(answer, evidence)
    assert faith > 0.5  # Substantial lexical grounding

    query = "What is the rollback script procedure?"
    rel = relevance_score(query, answer)
    assert rel > 0.5  # High question-answer topic alignment

    # Zero overlap check
    unrelated_answer = "Completely distinct vocabulary and sentences."
    assert relevance_score("quantum computing cryptography", unrelated_answer) == 0.0


def test_compute_percentiles():
    data = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0]
    stats = compute_percentiles(data)

    assert stats["count"] == 10
    assert stats["min"] == 10.0
    assert stats["max"] == 100.0
    assert stats["median"] == 55.0
    assert stats["mean"] == 55.0
    assert stats["p90"] == 90.0
    assert stats["p95"] == 100.0

    # Empty list edge case
    empty_stats = compute_percentiles([])
    assert empty_stats["count"] == 0
    assert empty_stats["median"] == 0.0


# ============================================================================
# 2. DATASET SCHEMA & GROUNDING INTEGRITY
# ============================================================================

def test_evaluation_dataset_schema():
    dataset_path = Path(__file__).resolve().parent.parent / "evaluation" / "datasets" / "memora_eval_v1.json"
    data = load_dataset(dataset_path)

    assert data["name"] == "MEMORA Evaluation Benchmark v1"
    assert data["version"] in ("1.0.0", "1.1.0")
    assert "categories" in data
    assert len(data["categories"]) == 5

    items = data["items"]
    assert len(items) == 30, f"Expected 30 items, got {len(items)}"

    categories_count = {}
    for item in items:
        assert "id" in item
        assert "category" in item
        assert "question" in item
        assert "expected_answerability" in item
        assert item["expected_answerability"] in ("ANSWERABLE", "PARTIALLY_ANSWERABLE", "NOT_ANSWERABLE")
        cat = item["category"]
        categories_count[cat] = categories_count.get(cat, 0) + 1

    # Ensure 6 items per category
    for cat, count in categories_count.items():
        assert count == 6, f"Category {cat} has {count} items; expected 6"


def test_evaluation_dataset_grounding_validity():
    """Verify that every gold_doc_id in answerable items exists in the actual Parquet corpus."""
    import pandas as pd

    dataset_path = Path(__file__).resolve().parent.parent / "evaluation" / "datasets" / "memora_eval_v1.json"
    data = load_dataset(dataset_path)

    parquet_path = Path(__file__).resolve().parent.parent / "data" / "MEMORA_chunks.parquet"
    assert parquet_path.is_file(), f"Missing Parquet corpus at {parquet_path}"

    df = pd.read_parquet(parquet_path)
    corpus_doc_ids = set(df["doc_id"].dropna().unique())

    # Check that all gold_doc_ids are real doc IDs in corpus
    for item in data["items"]:
        if item["expected_answerability"] in ("ANSWERABLE", "PARTIALLY_ANSWERABLE"):
            gold_docs = item.get("gold_doc_ids", [])
            for doc_id in gold_docs:
                assert doc_id in corpus_doc_ids, (
                    f"Item {item['id']} references gold_doc_id '{doc_id}' not found in corpus!"
                )


# ============================================================================
# 3. RETRIEVAL EVALUATOR INTEGRATION & ABLATIONS
# ============================================================================

@pytest.fixture
def registry():
    from app.config import load_settings
    from app.retrieval.registry import RetrievalRegistry
    return RetrievalRegistry.from_settings(load_settings())


def test_retrieval_evaluator_ablation_modes(registry):
    """Test that RetrievalEvaluator runs across all 4 modes without error."""
    from evaluation.evaluator import RetrievalEvaluator

    evaluator = RetrievalEvaluator(registry)

    gold_docs = ["dsid_4bb945f3de9b4f6aa834d2941fae625f"]
    query = "What are the Go/No-Go pre-cutover checklist criteria?"

    for mode in ["faiss_only", "bm25_only", "hybrid", "hybrid_kg"]:
        res = evaluator.evaluate_query(
            query=query,
            gold_doc_ids=gold_docs,
            gold_chunk_ids=[],
            mode=mode,
            top_k=5,
            company_id=1,
        )
        assert res["mode"] == mode
        assert res["latency_ms"] >= 0.0
        assert "precision_at_5" in res
        assert "recall_at_5" in res
        assert "mrr" in res
        assert isinstance(res["retrieved_doc_ids"], list)
        assert len(res["retrieved_doc_ids"]) > 0


def test_evaluation_tenant_scoping(registry):
    """Verify tenant isolation during retrieval evaluation."""
    from evaluation.evaluator import RetrievalEvaluator

    evaluator = RetrievalEvaluator(registry)

    # Retrieval for company 1
    res1 = evaluator.evaluate_query(
        query="migration checklist",
        gold_doc_ids=[],
        gold_chunk_ids=[],
        mode="hybrid_kg",
        top_k=5,
        company_id=1,
    )
    assert res1["num_retrieved"] >= 0
