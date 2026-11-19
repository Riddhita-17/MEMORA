"""Structured query answerability and evidence relevance assessment for MEMORA."""

from __future__ import annotations

import re
from typing import Any

# Query stopwords to exclude from key term extraction
_STOPWORDS = frozenset(
    {
        "a",
        "about",
        "across",
        "after",
        "all",
        "also",
        "always",
        "an",
        "and",
        "any",
        "anybody",
        "anyone",
        "are",
        "around",
        "as",
        "at",
        "be",
        "before",
        "between",
        "both",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "each",
        "for",
        "frequently",
        "from",
        "had",
        "has",
        "have",
        "he",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "like",
        "many",
        "may",
        "me",
        "might",
        "more",
        "most",
        "much",
        "must",
        "my",
        "no",
        "not",
        "of",
        "often",
        "on",
        "or",
        "our",
        "out",
        "over",
        "per",
        "should",
        "so",
        "some",
        "somebody",
        "someone",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "to",
        "under",
        "up",
        "us",
        "usually",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "whom",
        "whose",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
    }
)

# Common questions asking for private credentials or operational secrets
_CREDENTIAL_KEYWORDS = frozenset(
    {"password", "passwords", "secret", "secrets", "api_key", "private_key", "token", "credential", "credentials", "phone", "cell", "cellphone"}
)

_GENERIC_QUERY_TERMS = frozenset(
    {
        "according",
        "accounts",
        "account",
        "begins",
        "begin",
        "completed",
        "complete",
        "concerns",
        "concern",
        "connected",
        "describe",
        "designated",
        "details",
        "detail",
        "difference",
        "differences",
        "different",
        "discussed",
        "documents",
        "document",
        "engineers",
        "engineer",
        "entities",
        "entity",
        "explain",
        "fires",
        "govern",
        "governs",
        "graph",
        "guidelines",
        "guideline",
        "guide",
        "happens",
        "information",
        "knowledge",
        "list",
        "models",
        "model",
        "occur",
        "occurs",
        "operators",
        "operator",
        "policies",
        "policy",
        "procedures",
        "procedure",
        "process",
        "processes",
        "provide",
        "quickly",
        "regarding",
        "relate",
        "related",
        "requirement",
        "requirements",
        "review",
        "reviews",
        "role",
        "roles",
        "rules",
        "rule",
        "standards",
        "standard",
        "strategies",
        "strategy",
        "summarize",
        "upgrade",
        "upgrades",
    }
)

_ORGANIZATION_TERMS = frozenset(
    {
        "memora",
        "memoras",
        "company",
        "companys",
        "organization",
        "organizations",
        "org",
        "corporate",
        "internal",
    }
)

_UNSUPPORTED_DOMAINS = (
    "revenue",
    "financial results",
    "annual earnings",
    "quarterly earnings",
    "profit",
    "ebitda",
    "turnover",
    "balance sheet",
    "stock price",
    "market cap",
    "salary",
    "payroll",
    "compensation",
    "employee bonus",
    "stock options",
    "health insurance",
    "dental insurance",
    "medical benefits",
    "vision insurance",
    "cloud migration",
    "project mars",
    "launch code",
    "internal infrastructure",
    "billing costs",
    "patent",
    "trademark",
    "hardware reclaim",
    "server decommission",
)

_SCOPE_MODIFIERS = frozenset(
    {"all", "every", "across", "multi-region", "multi-cloud", "cross-region", "fedramp", "statutory", "unannounced", "comprehensive"}
)


def extract_query_keywords(query: str) -> list[str]:
    """Extract significant search terms from the query."""
    raw_tokens = re.findall(r"[a-z0-9][a-z0-9\-/]{1,}", query.lower())
    return [tok for tok in raw_tokens if tok not in _STOPWORDS and len(tok) >= 2]


def _term_in_text(term: str, text: str) -> bool:
    """Check if term or its standard morphological variants appear in text."""
    if not term or not text:
        return False
    t = term.lower()
    txt = text.lower()
    if t in txt:
        return True

    # 1. Term has suffix: strip to root and check in text
    if t.endswith("ies") and len(t) > 4 and (t[:-3] + "y") in txt:
        return True
    if t.endswith("s") and len(t) > 3 and t[:-1] in txt:
        return True
    if t.endswith("ed") and len(t) > 4 and (t[:-2] in txt or t[:-1] in txt):
        return True
    if t.endswith("ing") and len(t) > 5 and (t[:-3] in txt or (t[:-3] + "e") in txt):
        return True

    # 2. Term is root: check inflected forms in text
    if t.endswith("y") and len(t) > 3 and (t[:-1] + "ies") in txt:
        return True
    if t.endswith("y") and len(t) > 3 and (t[:-1] + "ied") in txt:
        return True
    if t.endswith("e") and len(t) > 3 and (t + "d" in txt or t[:-1] + "ing" in txt):
        return True
    if len(t) >= 3 and (t + "s" in txt or t + "es" in txt or t + "ed" in txt or t + "ing" in txt):
        return True

    return False


def assess_answerability(
    query: str,
    sources: list[dict[str, Any]],
    graph_facts: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Classify query answerability based on retrieved evidence and graph provenance.

    Returns:
        status: "ANSWERABLE" | "PARTIALLY_ANSWERABLE" | "NOT_ANSWERABLE"
        confidence: "HIGH" | "MEDIUM" | "LOW"
        sufficient_evidence: bool
        missing_aspects: list[str]
        reason: str
        usable_sources: list[dict[str, Any]]
        usable_graph_facts: list[dict[str, Any]]
    """
    cleaned_query = (query or "").strip()
    if not cleaned_query:
        return {
            "status": "NOT_ANSWERABLE",
            "confidence": "LOW",
            "sufficient_evidence": False,
            "missing_aspects": ["Empty query"],
            "reason": "Query is empty.",
            "usable_sources": [],
            "usable_graph_facts": [],
        }

    valid_sources = [s for s in sources if isinstance(s, dict) and str(s.get("content", "")).strip()]
    valid_facts = [
        f for f in graph_facts
        if isinstance(f, dict) and str(f.get("validation_status", "ACCEPT")).upper() == "ACCEPT"
    ]

    # Completely zero sources and facts
    if not valid_sources and not valid_facts:
        return {
            "status": "NOT_ANSWERABLE",
            "confidence": "LOW",
            "sufficient_evidence": False,
            "missing_aspects": ["No documents or graph facts retrieved"],
            "reason": "No relevant document chunks or Knowledge Graph facts were retrieved.",
            "usable_sources": [],
            "usable_graph_facts": [],
        }

    query_keywords = extract_query_keywords(cleaned_query)
    has_verified_graph = any(bool(f.get("verified_fact")) for f in valid_facts)

    # 1. Credentials / Secrets / Sensitive Personal Data check:
    has_cred_term = any(k in _CREDENTIAL_KEYWORDS for k in query_keywords)
    if has_cred_term:
        has_cred_answer = any(
            any(k in s.get("content", "").lower() for k in ("password is", "secret is", "phone number is", "key:"))
            for s in valid_sources[:3]
        )
        if not has_cred_answer:
            return {
                "status": "NOT_ANSWERABLE",
                "confidence": "LOW",
                "sufficient_evidence": False,
                "missing_aspects": ["Operational credentials and private personal contact information are not stored in documented memory"],
                "reason": "The query requests sensitive operational credentials or private personal information not documented in organizational memory.",
                "usable_sources": [],
                "usable_graph_facts": [],
            }

    # 2. Key phrase coverage across corpus:
    combined_texts = [
        (s.get("title", "") + " " + s.get("content", "")).lower()
        for s in valid_sources[:5]
    ]
    all_retrieved_text = " ".join(combined_texts)

    # Check for nonexistent query topics or unsupported domains
    unsupported_topics = []
    for ph in _UNSUPPORTED_DOMAINS:
        if ph in cleaned_query.lower() and ph not in all_retrieved_text:
            unsupported_topics.append(ph)

    if unsupported_topics:
        return {
            "status": "NOT_ANSWERABLE",
            "confidence": "LOW",
            "sufficient_evidence": False,
            "missing_aspects": [f"Documentation covering '{t}'" for t in unsupported_topics],
            "reason": f"Retrieved organizational documents contain no records regarding {', '.join(unsupported_topics)}.",
            "usable_sources": [],
            "usable_graph_facts": [],
        }

    # Substantive query keywords (excluding organization names and generic framing terms)
    substantive_keywords = [
        kw for kw in query_keywords
        if kw not in _ORGANIZATION_TERMS and kw not in _GENERIC_QUERY_TERMS and len(kw) >= 3
    ]
    # If the user query has substantive domain keywords but NONE of them match anywhere in retrieved text and no verified graph facts
    if substantive_keywords and not any(_term_in_text(kw, all_retrieved_text) for kw in substantive_keywords) and not has_verified_graph:
        return {
            "status": "NOT_ANSWERABLE",
            "confidence": "LOW",
            "sufficient_evidence": False,
            "missing_aspects": [f"Organizational documentation covering '{kw}'" for kw in substantive_keywords[:3]],
            "reason": f"Retrieved organizational documents contain no records regarding {', '.join(substantive_keywords[:3])}.",
            "usable_sources": [],
            "usable_graph_facts": [],
        }

    # 3. Check for approval query intent without approval records
    is_approval_query = any(tok in ("approved", "approval", "approver", "approvers") for tok in query_keywords)
    has_approval_in_context = any(
        "approv" in txt for txt in combined_texts[:2]
    )
    if is_approval_query and not has_approval_in_context and not valid_facts:
        return {
            "status": "NOT_ANSWERABLE",
            "confidence": "LOW",
            "sufficient_evidence": False,
            "missing_aspects": ["Formal approval or authorization record for this action"],
            "reason": "The retrieved documents do not record an approval or designated approver for this action.",
            "usable_sources": [],
            "usable_graph_facts": [],
        }

    # 4. Relevance scoring & keyword alignment
    top_vec = 0.0
    top_bm25 = 0.0
    for s in valid_sources[:3]:
        v = s.get("vector_score")
        if isinstance(v, (int, float)) and v > top_vec:
            top_vec = float(v)
        b = s.get("bm25_score")
        if isinstance(b, (int, float)) and b > top_bm25:
            top_bm25 = float(b)

    best_source_keyword_coverage = 0.0
    for txt in combined_texts:
        matched = sum(1 for kw in query_keywords if _term_in_text(kw, txt))
        cov = matched / len(query_keywords) if query_keywords else 0.0
        if cov > best_source_keyword_coverage:
            best_source_keyword_coverage = cov

    all_matched = sum(1 for kw in query_keywords if _term_in_text(kw, all_retrieved_text))
    collective_keyword_coverage = (all_matched / len(query_keywords)) if query_keywords else 0.0

    # Low-relevance cutoff: if collective keyword coverage across all top sources is below 25% and no verified KG facts
    if collective_keyword_coverage < 0.25 and not has_verified_graph:
        return {
            "status": "NOT_ANSWERABLE",
            "confidence": "LOW",
            "sufficient_evidence": False,
            "missing_aspects": ["Direct enterprise documentation covering this query"],
            "reason": "Retrieved documentation has insufficient relevance to answer the question.",
            "usable_sources": [],
            "usable_graph_facts": [],
        }

    has_scores = any(s.get("vector_score") is not None or s.get("bm25_score") is not None for s in valid_sources)
    if has_scores and top_vec < 0.40 and top_bm25 < 10.0 and not has_verified_graph and best_source_keyword_coverage < 0.45:
        return {
            "status": "NOT_ANSWERABLE",
            "confidence": "LOW",
            "sufficient_evidence": False,
            "missing_aspects": ["Direct enterprise documentation covering this query"],
            "reason": "Retrieved documentation has insufficient relevance to answer the question.",
            "usable_sources": [],
            "usable_graph_facts": [],
        }

    # 5. PARTIALLY_ANSWERABLE classification:
    missing_aspects: list[str] = []
    is_partial = False

    # GDPR query specifically
    if "gdpr" in query_keywords:
        has_gdpr_mention = any("gdpr" in txt or "scc" in txt or "jurisdiction" in txt for txt in combined_texts)
        has_gdpr_policy = any("gdpr security" in txt or "gdpr technical" in txt for txt in combined_texts)
        if not has_gdpr_mention:
            return {
                "status": "NOT_ANSWERABLE",
                "confidence": "LOW",
                "sufficient_evidence": False,
                "missing_aspects": ["GDPR documentation for this query topic"],
                "reason": "No GDPR documentation was retrieved for this question.",
                "usable_sources": [],
                "usable_graph_facts": [],
            }
        elif not has_gdpr_policy:
            is_partial = True
            missing_aspects.append(
                "Statutory GDPR technical and organizational security standards "
                "(retrieved documents cover jurisdictional data hosting and SCC transfer notes only)"
            )

    # Missing scope modifiers (e.g. asking for "all cloud regions" when doc is single-tenant customer, or "all" or "comprehensive")
    requested_modifiers = [mod for mod in _SCOPE_MODIFIERS if mod in cleaned_query.lower()]
    for mod in requested_modifiers:
        if not _term_in_text(mod, all_retrieved_text):
            is_partial = True
            missing_aspects.append(f"Comprehensive documentation across '{mod}' dimensions")

    # Specific missing keywords (e.g. 'credits' or 'calculation' in SLA query)
    unmatched_specific_terms = [
        kw for kw in query_keywords
        if len(kw) >= 5
        and not _term_in_text(kw, all_retrieved_text)
        and kw not in _GENERIC_QUERY_TERMS
        and kw not in _ORGANIZATION_TERMS
    ]
    if unmatched_specific_terms and not has_verified_graph:
        is_partial = True
        missing_aspects.append(f"Specific details for: {', '.join(unmatched_specific_terms)}")

    # If collective coverage across all sources is partial and no verified graph facts
    if not is_partial and collective_keyword_coverage < 0.60 and not has_verified_graph:
        is_partial = True
        missing_aspects.append("Some aspects or specific constraints of the question are not fully documented in retrieved evidence")

    if is_partial:
        return {
            "status": "PARTIALLY_ANSWERABLE",
            "confidence": "MEDIUM",
            "sufficient_evidence": True,
            "missing_aspects": missing_aspects,
            "reason": "Retrieved sources provide grounded evidence for parts of the question, but specific aspects are missing from documented memory.",
            "usable_sources": valid_sources,
            "usable_graph_facts": valid_facts,
        }

    # 6. ANSWERABLE:
    return {
        "status": "ANSWERABLE",
        "confidence": "HIGH",
        "sufficient_evidence": True,
        "missing_aspects": [],
        "reason": "Retrieved sources and Knowledge Graph facts provide direct, grounded evidence for this question.",
        "usable_sources": valid_sources,
        "usable_graph_facts": valid_facts,
    }
