"""Reusable text normalization, topic matching, and graph-evidence verification helpers.

Preserves and adapts the V6.2 domain matching rules from Riddhita's
``hybrid_retrieval.py`` with O(1) chunk lookup support and full ID provenance.
"""

from __future__ import annotations

from functools import lru_cache
import re
from typing import Any

_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s\-]")
_WHITESPACE_RE = re.compile(r"\s+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|[\r\n]+")
_SUPPORT_OWNERSHIP_RE = re.compile(
    r"\b(support owns|support team owns|support is responsible for|owned by support|handled by support)\b"
)

FINAL_VERIFIED_TOP_K = 10

ENTITY_ALIASES: dict[str, list[str]] = {
    "csm": [
        "csm",
        "customer success",
        "customer success manager",
        "customer success lead",
        "enterprise cs lead",
        "csem",
    ],
    "customer success": [
        "customer success",
        "customer success manager",
        "customer success lead",
        "csm",
        "csem",
        "enterprise cs lead",
    ],
    "support": [
        "support",
        "support team",
        "support lead",
        "support on duty",
    ],
    "incident commander": [
        "incident commander",
        "incident commander ic",
        "ic",
    ],
    "sre": [
        "sre",
        "sre on call",
        "sre oncall",
    ],
    "customer": [
        "customer",
        "customers",
        "customer team",
        "customer organization",
    ],
    "product manager for inference": [
        "product manager for inference",
        "inference product manager",
    ],
    "security": [
        "security",
        "security team",
    ],
}

CONCEPT_SYNONYMS: dict[str, list[str]] = {
    "communication": [
        "communication",
        "communications",
        "comms",
        "outreach",
        "customer communication",
        "customer communications",
    ],
    "updates": [
        "update",
        "updates",
        "customer update",
        "customer updates",
        "status update",
        "status updates",
    ],
    "customer": [
        "customer",
        "customers",
        "customer team",
        "enterprise customer",
        "customer account",
    ],
    "account": [
        "account",
        "accounts",
        "customer account",
        "customer accounts",
    ],
    "private": [
        "private",
        "private deployment",
        "private deployments",
        "private account",
        "private accounts",
    ],
    "dedicated": [
        "dedicated",
        "dedicated customer",
        "dedicated customers",
        "dedicated deployment",
        "dedicated deployments",
        "dedicated account",
        "dedicated accounts",
    ],
    "enterprise": [
        "enterprise",
        "enterprise customer",
        "enterprise customers",
        "enterprise account",
        "enterprise accounts",
    ],
}

RELATIONSHIP_KEYWORDS: dict[str, list[str]] = {
    "OWNS": ["owns", "own", "owner", "responsible for"],
    "RESPONSIBLE_FOR": ["responsible for", "responsibility"],
    "MANAGES": ["manages", "manage", "management"],
    "WORKS_ON": ["works on", "working on"],
    "REVIEWS": ["review", "reviews", "reviewed", "reviewing"],
}

_GRAPH_STOP_WORDS = frozenset(
    {
        "who",
        "what",
        "where",
        "when",
        "why",
        "how",
        "is",
        "are",
        "the",
        "a",
        "an",
        "and",
        "or",
        "for",
        "to",
        "of",
        "in",
        "on",
        "with",
        "does",
        "do",
        "manages",
        "manage",
        "owns",
        "responsible",
        "responsibility",
    }
)


@lru_cache(maxsize=2048)
def _normalize_str_cached(raw: str) -> str:
    cleaned = _NON_ALNUM_RE.sub(" ", raw.lower())
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def normalize_text(text: Any) -> str:
    """Lowercase and normalize punctuation to spaces while keeping hyphens."""
    if text is None:
        return ""
    if isinstance(text, str):
        return _normalize_str_cached(text)
    return _normalize_str_cached(str(text))


_NORMALIZED_CONCEPT_SYNONYMS: dict[str, tuple[str, ...]] = {
    concept: tuple(
        norm for norm in (_normalize_str_cached(syn) for syn in synonyms) if norm
    )
    for concept, synonyms in CONCEPT_SYNONYMS.items()
}


@lru_cache(maxsize=512)
def _detect_question_topics_cached(raw_question: str) -> frozenset[str]:
    """Detect domain question topics for relationship & evidence scoring (cached)."""
    q = _normalize_str_cached(raw_question)
    topics: set[str] = set()

    if any(
        w in q
        for w in (
            "communication",
            "communications",
            "comms",
            "outreach",
            "customer updates",
            "customer update",
        )
    ):
        topics.add("CUSTOMER_COMMUNICATION")

    if any(
        w in q
        for w in (
            "private account",
            "private accounts",
            "private",
            "dedicated account",
            "dedicated accounts",
            "dedicated",
            "enterprise account",
            "enterprise accounts",
            "enterprise",
        )
    ):
        topics.add("PRIVATE_ACCOUNT")

    if any(
        w in q
        for w in (
            "responsible",
            "responsibility",
            "owner",
            "owns",
            "who handles",
            "who manages",
        )
    ):
        topics.add("RESPONSIBILITY")

    if any(
        w in q
        for w in (
            "security",
            "security sign off",
            "security approval",
            "security sensitive",
            "compliance",
            "security review",
        )
    ):
        topics.add("SECURITY_APPROVAL")

    if any(
        w in q
        for w in (
            "release approval",
            "release approvals",
            "approves",
            "approval",
            "approvals",
            "sign off",
            "signoff",
        )
    ):
        topics.add("RELEASE_APPROVAL")

    if any(
        w in q
        for w in (
            "go no go",
            "go or no go",
            "go no go decision",
            "release decision",
            "release decisions",
            "final decision",
        )
    ):
        topics.add("RELEASE_DECISION")

    return frozenset(topics)


def detect_question_topics(question: str) -> set[str]:
    """Detect domain question topics for relationship & evidence scoring."""
    return set(_detect_question_topics_cached(str(question or "")))


@lru_cache(maxsize=512)
def _extract_target_concepts_cached(raw_target: str) -> frozenset[str]:
    norm_target = _normalize_str_cached(raw_target)
    concepts: set[str] = set()
    for concept, synonyms in _NORMALIZED_CONCEPT_SYNONYMS.items():
        if any(syn in norm_target for syn in synonyms):
            concepts.add(concept)
    if not concepts and norm_target:
        concepts.add(norm_target)
    return frozenset(concepts)


def extract_target_concepts(target: str) -> set[str]:
    """Extract canonical concept groups represented in a target phrase."""
    return set(_extract_target_concepts_cached(str(target or "")))


def calculate_target_concept_match(target: str, sentence: str) -> float:
    """Measure how strongly a candidate sentence matches the target concept."""
    target_concepts = extract_target_concepts(target)
    norm_sentence = normalize_text(sentence)
    norm_target = normalize_text(target)

    if not target_concepts:
        return 0.0
    if norm_target and norm_target in norm_sentence:
        return 1.0

    matched = 0
    for concept in target_concepts:
        if concept == norm_target:
            words = [
                w
                for w in norm_target.split()
                if w not in {"and", "or", "the", "a", "an"}
            ]
            if words and all(w in norm_sentence for w in words):
                matched += 1
        else:
            synonyms = CONCEPT_SYNONYMS.get(concept, [])
            if any(normalize_text(syn) in norm_sentence for syn in synonyms):
                matched += 1
    return matched / len(target_concepts)


def entity_matches(entity_name: str, sentence: str) -> bool:
    """Check whether an entity or one of its aliases appears in a sentence."""
    entity = normalize_text(entity_name)
    norm_sentence = normalize_text(sentence)
    aliases = ENTITY_ALIASES.get(entity, [entity])
    return any(
        normalize_text(alias) and normalize_text(alias) in norm_sentence
        for alias in aliases
    )


def relationship_matches(relation: str, sentence: str) -> bool:
    """Check whether predicate keywords appear in a candidate sentence."""
    norm_relation = normalize_text(relation)
    norm_sentence = normalize_text(sentence)
    keywords = RELATIONSHIP_KEYWORDS.get(norm_relation.upper(), [norm_relation])
    return any(normalize_text(kw) in norm_sentence for kw in keywords if normalize_text(kw))


def topic_matches(question: str, sentence: str) -> float:
    """Return fraction of detected question topics supported by a sentence."""
    question_topics = detect_question_topics(question)
    if not question_topics:
        return 1.0

    norm_sentence = normalize_text(sentence)
    matches = 0
    if "CUSTOMER_COMMUNICATION" in question_topics and any(
        w in norm_sentence
        for w in (
            "communication",
            "communications",
            "comms",
            "customer update",
            "customer updates",
            "outreach",
            "customer",
        )
    ):
        matches += 1
    if "PRIVATE_ACCOUNT" in question_topics and any(
        w in norm_sentence for w in ("private", "dedicated", "enterprise")
    ):
        matches += 1
    if "RESPONSIBILITY" in question_topics and any(
        w in norm_sentence for w in ("owns", "responsible", "owner", "manages")
    ):
        matches += 1
    return matches / len(question_topics)


def detect_direct_relationship(
    question: str,
    source: str,
    target: str,
    relation: str,
    sentence: str,
) -> dict[str, Any]:
    """Verify whether a short evidence span explicitly states a relationship."""
    raw_sentence = str(sentence or "")
    norm_sentence = normalize_text(raw_sentence)
    norm_source = normalize_text(source)

    if norm_source == "support":
        source_match = bool(
            re.search(r"\bsupport\b", norm_sentence)
            and re.search(
                r"\b(owns|own|owner|responsible for|manages|handles)\b",
                norm_sentence,
            )
        )
    else:
        source_match = entity_matches(source, raw_sentence)

    target_concept_score = calculate_target_concept_match(target, raw_sentence)
    target_match = target_concept_score >= 0.50
    relation_match = relationship_matches(relation, raw_sentence)
    topic_score = float(topic_matches(question, raw_sentence))

    communication_match = float(
        any(
            w in norm_sentence
            for w in (
                "communication",
                "communications",
                "comms",
                "customer update",
                "customer updates",
                "outreach",
            )
        )
    )
    private_match = float(
        any(w in norm_sentence for w in ("private", "dedicated", "enterprise"))
    )

    if normalize_text(relation) == "reviews":
        ownership_context = relation_match
    else:
        ownership_context = bool(
            re.search(r"\b(owns|own|responsible for|manages)\b", norm_sentence)
        )

    direct = bool(
        source_match
        and target_match
        and relation_match
        and topic_score > 0
        and ownership_context
    )

    score = (
        0.25 * float(source_match)
        + 0.30 * target_concept_score
        + 0.20 * float(relation_match)
        + 0.10 * topic_score
        + 0.10 * communication_match
        + 0.05 * private_match
    )
    if direct:
        score = min(score + 0.10, 1.0)

    return {
        "direct_relationship": direct,
        "direct_score": round(score, 4),
        "direct_sentence": raw_sentence,
        "source_match": bool(source_match),
        "target_match": bool(target_match),
        "target_concept_score": round(target_concept_score, 4),
        "relationship_match": bool(relation_match),
        "topic_match": round(topic_score, 4),
        "communication_match": communication_match,
        "private_match": private_match,
    }


def calculate_evidence_score(
    semantic_score: float,
    source_match: bool,
    target_concept_score: float,
    relationship_match_flag: bool,
    topic_match_val: float,
    question_score: float,
    direct_score: float,
    direct_relationship_flag: bool,
    question_relevance: float,
) -> float:
    """Compute composite evidence support score capped at 1.0."""
    score = (
        0.10 * semantic_score
        + 0.10 * float(source_match)
        + 0.10 * target_concept_score
        + 0.10 * float(relationship_match_flag)
        + 0.10 * topic_match_val
        + 0.10 * question_score
        + 0.20 * direct_score
        + 0.10 * float(direct_relationship_flag)
        + 0.10 * max(question_relevance, 0.0)
    )
    return round(min(score, 1.0), 4)


def calculate_graph_question_relevance(
    question: str,
    graph_result: dict[str, Any],
) -> float:
    """Score relevance of a graph relationship record to the user's question."""
    topics = detect_question_topics(question)
    norm_q = normalize_text(question)
    source = normalize_text(graph_result.get("source", ""))
    target = normalize_text(graph_result.get("target", ""))
    relation = normalize_text(graph_result.get("relationship", ""))
    surface = normalize_text(graph_result.get("source_surface_form", ""))

    score = 0.0
    q_words = {
        word
        for word in norm_q.split()
        if word not in _GRAPH_STOP_WORDS and len(word) > 2
    }
    graph_text = f"{source} {surface} {target}"

    if q_words:
        matched = sum(1 for word in q_words if word in graph_text)
        score += 0.70 * (matched / len(q_words))

    if "RESPONSIBILITY" in topics and relation in {
        "owns",
        "responsible for",
        "manages",
    }:
        score += 0.20

    reviewer_terms = {"review", "reviews", "reviewer", "reviewers"}
    if (
        "CUSTOMER_COMMUNICATION" in topics
        and relation == "reviews"
        and any(term in norm_q.split() for term in reviewer_terms)
    ):
        score += 0.20

    if "PRIVATE_ACCOUNT" in topics and any(
        term in target for term in ("private", "dedicated", "enterprise")
    ):
        score += 0.10

    if "CUSTOMER_COMMUNICATION" in topics and any(
        term in target
        for term in ("communication", "communications", "updates", "customer", "outreach")
    ):
        score += 0.10

    return round(score, 4)


def is_private_account_relationship(graph_result: dict[str, Any]) -> bool:
    """Return True if the relationship target pertains to private/dedicated/enterprise tiers."""
    target = normalize_text(graph_result.get("target", ""))
    return any(term in target for term in ("private", "dedicated", "enterprise"))


def link_graph_to_documents(
    question: str,
    graph_results: list[dict[str, Any]],
    vector_results: list[dict[str, Any]],
    chunk_lookup: dict[str, dict[str, Any]],
    company_id: int | str | None = None,
) -> list[dict[str, Any]]:
    """Link graph relationships to exact provenance chunks or candidate vector hits."""
    linked: list[dict[str, Any]] = []
    span_cache: dict[str, list[tuple[str, str]]] = {}

    def _get_spans(chunk_key: str, text: str) -> list[tuple[str, str]]:
        cached = span_cache.get(chunk_key)
        if cached is not None:
            return cached
        spans = [
            (span_str, normalize_text(span_str))
            for raw_span in _SENTENCE_SPLIT_RE.split(text)
            if (span_str := raw_span.strip())
        ]
        span_cache[chunk_key] = spans
        return spans

    for graph in graph_results:
        props = graph.get("relationship_properties") or {}
        source_chunk_id = str(
            graph.get("source_chunk_id") or props.get("source_chunk_id") or ""
        ).strip()
        source_doc_id = str(
            graph.get("source_doc_id") or props.get("source_doc_id") or ""
        ).strip()

        candidates: list[dict[str, Any]] = (
            [] if source_chunk_id else list(vector_results)
        )

        if source_chunk_id and source_chunk_id in chunk_lookup:
            row = chunk_lookup[source_chunk_id]
            c_id = row.get("company_id")
            if c_id is None or str(c_id) == str(company_id):
                row_doc_id = str(row.get("doc_id") or "").strip()
                if not source_doc_id or row_doc_id == source_doc_id:
                    candidates.append(
                        {
                            "score": 0.0,
                            "chunk_id": source_chunk_id,
                            "doc_id": row_doc_id,
                            "company_id": c_id,
                            "title": str(row.get("title") or ""),
                            "content": str(row.get("content") or ""),
                        }
                    )

        q_rel = calculate_graph_question_relevance(question, graph)
        is_support_source = normalize_text(graph["source"]) == "support"
        evidence_candidates: list[dict[str, Any]] = []
        for candidate in candidates:
            content = str(candidate.get("content") or "")
            cand_key = str(candidate.get("chunk_id") or "") or content[:80]
            spans = _get_spans(cand_key, content)
            valid_spans: list[dict[str, Any]] = []
            for span, norm_span in spans:
                rel_info = detect_direct_relationship(
                    question,
                    graph["source"],
                    graph["target"],
                    graph["relationship"],
                    span,
                )
                explicit_ownership = True
                if is_support_source:
                    explicit_ownership = bool(_SUPPORT_OWNERSHIP_RE.search(norm_span))
                if (
                    rel_info["direct_relationship"]
                    and rel_info["source_match"]
                    and rel_info["target_match"]
                    and rel_info["relationship_match"]
                    and explicit_ownership
                ):
                    valid_spans.append(rel_info)

            if valid_spans:
                best_rel = max(valid_spans, key=lambda item: item["direct_score"])
                evidence_content = best_rel["direct_sentence"]
            else:
                best_rel = detect_direct_relationship(
                    question,
                    graph["source"],
                    graph["target"],
                    graph["relationship"],
                    "",
                )
                best_rel["direct_relationship"] = False
                evidence_content = content

            ev_score = calculate_evidence_score(
                float(candidate.get("score") or 0.0),
                best_rel["source_match"],
                best_rel["target_concept_score"],
                best_rel["relationship_match"],
                best_rel["topic_match"],
                q_rel,
                best_rel["direct_score"],
                best_rel["direct_relationship"],
                q_rel,
            )
            evidence_candidates.append(
                {
                    "title": str(candidate.get("title") or ""),
                    "content": evidence_content,
                    "chunk_id": str(candidate.get("chunk_id") or ""),
                    "doc_id": str(candidate.get("doc_id") or ""),
                    "semantic_score": float(candidate.get("score") or 0.0),
                    "evidence_score": ev_score,
                    "question_relevance": q_rel,
                    **best_rel,
                }
            )

        evidence_candidates.sort(key=lambda item: item["evidence_score"], reverse=True)
        linked.append({"graph": graph, "evidence": evidence_candidates[:3]})

    return linked


def get_verified_relationships(
    question: str,
    linked_results: list[dict[str, Any]],
    top_k: int = FINAL_VERIFIED_TOP_K,
) -> list[dict[str, Any]]:
    """Filter linked relationships down to evidence-verified triples with full IDs."""
    topics = detect_question_topics(question)
    verified: list[dict[str, Any]] = []

    for item in linked_results:
        graph = item["graph"]
        if float(graph.get("question_relevance") or 0.0) < 0.50:
            continue
        if "PRIVATE_ACCOUNT" in topics and not is_private_account_relationship(graph):
            continue

        best_evidence = next(
            (
                ev
                for ev in item.get("evidence", [])
                if (
                    ev.get("direct_relationship")
                    and ev.get("source_match")
                    and ev.get("target_match")
                    and ev.get("relationship_match")
                    and float(ev.get("topic_match") or 0.0) > 0
                )
            ),
            None,
        )
        if best_evidence is None:
            continue

        verified.append(
            {
                "relationship_id": graph.get("relationship_id", ""),
                "source_entity_id": graph.get("source_entity_id", ""),
                "source": graph["source"],
                "source_type": graph.get("source_type", ""),
                "relationship": graph["relationship"],
                "target_entity_id": graph.get("target_entity_id", ""),
                "target": graph["target"],
                "target_type": graph.get("target_type", ""),
                "validation_status": graph.get("validation_status", ""),
                "confidence": graph.get("confidence", ""),
                "graph_backend": graph.get("graph_backend", ""),
                "graph_score": graph.get("score", 0.0),
                "question_relevance": graph.get("question_relevance", 0.0),
                "evidence_score": best_evidence["evidence_score"],
                "direct_score": best_evidence["direct_score"],
                "evidence": best_evidence["content"],
                "title": best_evidence["title"],
                "source_doc_id": best_evidence.get("doc_id")
                or graph.get("source_doc_id", ""),
                "source_chunk_id": best_evidence.get("chunk_id")
                or graph.get("source_chunk_id", ""),
            }
        )

    norm_q = normalize_text(question)
    hosted_q = any(t in norm_q for t in ("hosted", "self serve", "self-serve"))
    verified.sort(
        key=lambda x: (
            int(
                hosted_q
                and any(
                    t in normalize_text(x["target"])
                    for t in ("hosted", "self serve", "self-serve")
                )
            ),
            x["question_relevance"],
            x["direct_score"],
            x["evidence_score"],
            x["graph_score"],
        ),
        reverse=True,
    )
    return verified[:top_k]
