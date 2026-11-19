"""Information retrieval, answer quality, and statistical evaluation metrics."""

from __future__ import annotations

import math
import re
import statistics
from typing import Any, Sequence

# Standard English stop words for lexical grounding and relevance computation
_STOP_WORDS = {
    "a", "about", "above", "after", "again", "against", "all", "am", "an", "and",
    "any", "are", "aren't", "as", "at", "be", "because", "been", "before", "being",
    "below", "between", "both", "but", "by", "can", "can't", "cannot", "could",
    "couldn't", "did", "didn't", "do", "does", "doesn't", "doing", "don't", "down",
    "during", "each", "few", "for", "from", "further", "had", "hadn't", "has",
    "hasn't", "have", "haven't", "having", "he", "he'd", "he'll", "he's", "her",
    "here", "here's", "hers", "herself", "him", "himself", "his", "how", "how's",
    "i", "i'd", "i'll", "i'm", "i've", "if", "in", "into", "is", "isn't", "it",
    "it's", "its", "itself", "let's", "me", "more", "most", "mustn't", "my",
    "myself", "no", "nor", "not", "of", "off", "on", "once", "only", "or", "other",
    "ought", "our", "ours", "ourselves", "out", "over", "own", "same", "shan't",
    "she", "she'd", "she'll", "she's", "should", "shouldn't", "so", "some", "such",
    "than", "that", "that's", "the", "their", "theirs", "them", "themselves", "then",
    "there", "there's", "these", "they", "they'd", "they'll", "they're", "they've",
    "this", "those", "through", "to", "too", "under", "until", "up", "very", "was",
    "wasn't", "we", "we'd", "we'll", "we're", "we've", "were", "weren't", "what",
    "what's", "when", "when's", "where", "where's", "which", "while", "who", "who's",
    "whom", "why", "why's", "with", "won't", "would", "wouldn't", "you", "you'd",
    "you'll", "you're", "you've", "your", "yours", "yourself", "yourselves"
}


def _tokenize(text: str) -> list[str]:
    """Extract lowercase alphanumeric tokens."""
    return re.findall(r"[a-z0-9]+", str(text or "").lower())


def _content_words(text: str) -> set[str]:
    """Extract non-stopword tokens of length >= 2."""
    tokens = _tokenize(text)
    return {t for t in tokens if len(t) >= 2 and t not in _STOP_WORDS}


def precision_at_k(retrieved_ids: Sequence[str], gold_ids: Sequence[str], k: int) -> float:
    """
    Compute Precision@K.

    Definition:
        Precision@K = (Number of relevant items in top-K) / K
    """
    if k <= 0:
        return 0.0
    gold_set = set(gold_ids)
    if not gold_set:
        return 1.0 if not retrieved_ids else 0.0
    top_k_items = list(retrieved_ids)[:k]
    hits = sum(1 for item in top_k_items if item in gold_set)
    return round(hits / float(k), 4)


def recall_at_k(retrieved_ids: Sequence[str], gold_ids: Sequence[str], k: int) -> float:
    """
    Compute Recall@K.

    Definition:
        Recall@K = (Number of relevant items in top-K) / (Total number of relevant items)
    """
    gold_set = set(gold_ids)
    if not gold_set or k <= 0:
        return 0.0
    top_k_items = set(list(retrieved_ids)[:k])
    hits = len(top_k_items & gold_set)
    return round(hits / float(len(gold_set)), 4)


def mrr_score(retrieved_ids: Sequence[str], gold_ids: Sequence[str], max_k: int = 10) -> float:
    """
    Compute Mean Reciprocal Rank (MRR).

    Definition:
        RR = 1 / rank of first relevant item in retrieved list (1-indexed), or 0.0 if none found.
    """
    gold_set = set(gold_ids)
    if not gold_set:
        return 0.0
    for rank, item in enumerate(list(retrieved_ids)[:max_k], start=1):
        if item in gold_set:
            return round(1.0 / float(rank), 4)
    return 0.0


def citation_metrics(cited_ids: Sequence[str], gold_ids: Sequence[str]) -> dict[str, float]:
    """
    Evaluate citation correctness (Precision, Recall, F1) against gold documents.
    """
    cited_set = {str(c).strip() for c in cited_ids if str(c).strip()}
    gold_set = {str(g).strip() for g in gold_ids if str(g).strip()}

    if not cited_set and not gold_set:
        return {"precision": 1.0, "recall": 1.0, "f1": 1.0}
    if not cited_set and gold_set:
        return {"precision": 0.0, "recall": 0.0, "f1": 0.0}
    if cited_set and not gold_set:
        return {"precision": 0.0, "recall": 0.0, "f1": 0.0}

    hits = len(cited_set & gold_set)
    precision = hits / len(cited_set)
    recall = hits / len(gold_set)
    if precision + recall > 0:
        f1 = (2.0 * precision * recall) / (precision + recall)
    else:
        f1 = 0.0

    return {
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
    }


def normalize_answerability(status_or_ans: str | None) -> str:
    """Normalize system status or answerability string to canonical enum."""
    raw = str(status_or_ans or "").strip().upper()
    if raw in ("ANSWERABLE", "VERIFIED"):
        return "ANSWERABLE"
    if raw in ("PARTIALLY_ANSWERABLE", "PARTIALLY_VERIFIED", "PARTIAL"):
        return "PARTIALLY_ANSWERABLE"
    if raw in ("NOT_ANSWERABLE", "UNVERIFIED", "INSUFFICIENT_EVIDENCE", "RATE_LIMITED", "REFUSAL"):
        return "NOT_ANSWERABLE"
    return "NOT_ANSWERABLE"


def answerability_match(predicted: str | None, expected: str) -> bool:
    """Return True if predicted answerability matches expected ground truth."""
    return normalize_answerability(predicted) == normalize_answerability(expected)


def abstention_accuracy(is_abstention: bool, expected_status: str) -> float:
    """
    Return 1.0 if abstention behavior was correct, 0.0 otherwise.

    - For NOT_ANSWERABLE queries, correct behavior is to abstain (refusal).
    - For ANSWERABLE queries, correct behavior is not to abstain.
    """
    norm_exp = normalize_answerability(expected_status)
    if norm_exp == "NOT_ANSWERABLE":
        return 1.0 if is_abstention else 0.0
    return 1.0 if not is_abstention else 0.0


def faithfulness_score(answer_text: str, evidence_texts: Sequence[str]) -> float:
    """
    Compute lexical and claim grounding score of answer text against retrieved evidence.

    Measures fraction of significant content words in the generated answer that are
    grounded in the evidence snippets.
    """
    ans_words = _content_words(answer_text)
    if not ans_words:
        return 1.0 if not answer_text.strip() else 0.0

    evidence_combined = " ".join(evidence_texts)
    evidence_words = _content_words(evidence_combined)

    if not evidence_words:
        return 0.0

    grounded_words = ans_words & evidence_words
    return round(len(grounded_words) / float(len(ans_words)), 4)


def relevance_score(question: str, answer_text: str) -> float:
    """
    Compute question-answer relevance based on shared content vocabulary.
    """
    q_words = _content_words(question)
    if not q_words:
        return 1.0
    a_words = _content_words(answer_text)
    if not a_words:
        return 0.0
    overlap = q_words & a_words
    return round(len(overlap) / float(len(q_words)), 4)


def compute_percentiles(values: Sequence[float]) -> dict[str, float]:
    """Compute summary statistics: mean, median (P50), P90, P95, min, max, std."""
    if not values:
        return {
            "count": 0,
            "mean": 0.0,
            "median": 0.0,
            "p90": 0.0,
            "p95": 0.0,
            "min": 0.0,
            "max": 0.0,
            "std": 0.0,
        }

    clean = sorted([float(v) for v in values])
    n = len(clean)
    mean_val = sum(clean) / float(n)

    def _p(p: float) -> float:
        idx = int(math.ceil((p / 100.0) * n)) - 1
        return clean[max(0, min(idx, n - 1))]

    variance = sum((x - mean_val) ** 2 for x in clean) / float(n) if n > 1 else 0.0
    std_val = math.sqrt(variance)

    return {
        "count": n,
        "mean": round(mean_val, 2),
        "median": round(float(statistics.median(clean)), 2),
        "p90": round(_p(90), 2),
        "p95": round(_p(95), 2),
        "min": round(clean[0], 2),
        "max": round(clean[-1], 2),
        "std": round(std_val, 2),
    }
