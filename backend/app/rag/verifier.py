"""Answer grounding and contextual verification reused and extended with KG validation."""

from __future__ import annotations

import re
from typing import Any, Callable

from app.rag.prompt import compact_evidence_snippet


def _extract_citation_sets(answer: str) -> tuple[set[str], set[str]]:
    """Extract cited Evidence N and Graph Fact M tags, expanding short numeric ranges."""
    cited_evidence: set[str] = {
        f"Evidence {num}"
        for num in re.findall(r"Evidence\s+(\d+)", answer, flags=re.IGNORECASE)
    }
    for block in re.findall(r"\[Evidence\s+([^\]]+)\]", answer, flags=re.IGNORECASE):
        for num in re.findall(r"\b(\d+)\b", block):
            cited_evidence.add(f"Evidence {num}")

    for start_s, end_s in re.findall(
        r"Evidence\s+(\d+)\s*[-–—]\s*(\d+)", answer, flags=re.IGNORECASE
    ):
        start_i, end_i = int(start_s), int(end_s)
        if start_i <= end_i and (end_i - start_i) <= 20:
            for idx in range(start_i, end_i + 1):
                cited_evidence.add(f"Evidence {idx}")

    cited_graph: set[str] = {
        f"Graph Fact {num}"
        for num in re.findall(r"Graph\s+Fact\s+(\d+)", answer, flags=re.IGNORECASE)
    }
    for block in re.findall(r"\[Graph\s+Fact\s+([^\]]+)\]", answer, flags=re.IGNORECASE):
        for num in re.findall(r"\b(\d+)\b", block):
            cited_graph.add(f"Graph Fact {num}")

    for start_s, end_s in re.findall(
        r"Graph\s+Fact\s+(\d+)\s*[-–—]\s*(\d+)", answer, flags=re.IGNORECASE
    ):
        start_i, end_i = int(start_s), int(end_s)
        if start_i <= end_i and (end_i - start_i) <= 20:
            for idx in range(start_i, end_i + 1):
                cited_graph.add(f"Graph Fact {idx}")

    return cited_evidence, cited_graph


_CITED_CHAR_BUDGETS = {
    1: 1800,
    2: 1600,
    3: 1500,
    4: 1400,
    5: 1200,
}
_UNCITED_CHAR_BUDGETS = {
    1: 800,
    2: 700,
    3: 600,
}


def _format_evidence(
    rag_context: dict[str, Any],
    *,
    cited_evidence_ids: set[str] | None = None,
    cited_graph_ids: set[str] | None = None,
) -> str:
    """Convert retrieved document evidence and KG facts into compact text for verification."""
    query = str(rag_context.get("query", "")).strip()
    evidence = (
        rag_context.get("sources")
        or rag_context.get("context")
        or []
    )
    graph_facts = rag_context.get("graph_facts") or []

    if isinstance(evidence, str):
        formatted_docs = compact_evidence_snippet(evidence, 2400, query=query)
    else:
        if isinstance(evidence, dict):
            evidence = [evidence]
        if not isinstance(evidence, list):
            evidence = []

        cited_ev_lower = {e.casefold() for e in (cited_evidence_ids or set())}
        formatted: list[str] = []
        for index, item in enumerate(evidence, start=1):
            if isinstance(item, str):
                formatted.append(compact_evidence_snippet(item, 850, query=query))
                continue
            if not isinstance(item, dict):
                continue

            evidence_id = str(item.get("evidence_id", f"Evidence {index}"))
            is_cited = evidence_id.casefold() in cited_ev_lower
            if cited_ev_lower and not is_cited and index > 3:
                continue

            if is_cited:
                char_limit = _CITED_CHAR_BUDGETS.get(index, 750)
            else:
                char_limit = _UNCITED_CHAR_BUDGETS.get(index, 650)

            title = item.get("title", "Unknown document")
            doc_id = item.get("doc_id", "Unknown document ID")
            chunk_id = item.get("chunk_id", "Unknown chunk ID")
            content = compact_evidence_snippet(
                item.get("content", ""),
                char_limit,
                query=query,
            )

            formatted.append(
                f"[{evidence_id}] {title} | Document ID: {doc_id} | Chunk ID: {chunk_id}\n"
                f"Content: {content}"
            )
        formatted_docs = "\n\n".join(formatted)

    formatted_graph: list[str] = []
    cited_gf_lower = {g.casefold() for g in (cited_graph_ids or set())}
    if isinstance(graph_facts, list):
        for index, fact in enumerate(graph_facts, start=1):
            if not isinstance(fact, dict):
                continue
            fact_id = str(fact.get("graph_fact_id") or f"Graph Fact {index}")
            is_cited = fact_id.casefold() in cited_gf_lower
            # Token budget optimization: if graph citations are present, only include cited facts
            if cited_gf_lower:
                if not is_cited:
                    continue
            elif not cited_ev_lower and index > 2:
                continue
            elif cited_ev_lower:
                # If document evidence was cited and no graph fact was cited, omit graph facts from verification
                continue

            ev_text = compact_evidence_snippet(fact.get("evidence", ""), 220)
            formatted_graph.append(
                f"[{fact_id}] {fact.get('source', 'Unknown')} "
                f"--{fact.get('relationship', '')}--> {fact.get('target', 'Unknown')} "
                f"(Rel: {fact.get('relationship_id', 'Unknown')}, "
                f"Entity: {fact.get('source_entity_id', 'Unknown')}, "
                f"Document ID: {fact.get('source_doc_id', 'Unknown')}, "
                f"Chunk ID: {fact.get('source_chunk_id', 'Unknown')})\n"
                f"Evidence: {ev_text}"
            )

    parts = [part for part in (formatted_docs, "\n\n".join(formatted_graph)) if part.strip()]
    return "\n\n".join(parts)


def _validate_citations(
    answer: str,
    rag_context: dict[str, Any],
) -> tuple[bool, str]:
    """
    Validate [Evidence N] and [Graph Fact M] references locally before spending an LLM call.

    Returns (valid, reason). Checks identifier existence, not semantic support.
    """
    sources = rag_context.get("sources") or rag_context.get("context") or []
    if isinstance(sources, dict):
        sources = [sources]
    if not isinstance(sources, list):
        sources = []

    graph_facts = rag_context.get("graph_facts") or []
    if not isinstance(graph_facts, list):
        graph_facts = []

    valid_evidence_ids = {
        str(item.get("evidence_id", f"Evidence {index}")).strip().casefold()
        for index, item in enumerate(sources, start=1)
        if isinstance(item, dict)
    }
    valid_graph_ids = {
        str(item.get("graph_fact_id", f"Graph Fact {index}")).strip().casefold()
        for index, item in enumerate(graph_facts, start=1)
        if isinstance(item, dict)
    }

    cited_evidence, cited_graph = _extract_citation_sets(answer)

    if not cited_evidence and not cited_graph:
        return False, "Answer contains no evidence citations."

    invalid_evidence = sorted(
        val for val in cited_evidence if val.casefold() not in valid_evidence_ids
    )
    invalid_graph = sorted(
        val for val in cited_graph if val.casefold() not in valid_graph_ids
    )
    invalid = invalid_evidence + invalid_graph
    if invalid:
        return False, "Answer cites unknown evidence identifiers: " + ", ".join(invalid)

    return True, "All cited evidence identifiers exist."


def verify_answer(
    answer: str,
    rag_context: dict[str, Any],
    llm_callable: Callable[[str], str],
) -> dict[str, Any]:
    """
    Verify factual support and contextual relevance across document and KG evidence.

    Citation identifiers are checked locally first. The LLM then checks whether
    claims are actually supported by the cited evidence and Knowledge Graph facts.
    """
    if not isinstance(answer, str) or not answer.strip():
        return {
            "verified": False,
            "confidence": "LOW",
            "reason": "Empty answer.",
        }

    if not isinstance(rag_context, dict):
        return {
            "verified": False,
            "confidence": "LOW",
            "reason": "Invalid RAG context.",
        }

    if not callable(llm_callable):
        return {
            "verified": False,
            "confidence": "LOW",
            "reason": "Verification provider is not callable.",
        }

    query = str(rag_context.get("query", "")).strip()
    sources = rag_context.get("sources") or rag_context.get("context") or []
    graph_facts = rag_context.get("graph_facts") or []
    if not sources and not graph_facts:
        return {
            "verified": False,
            "confidence": "LOW",
            "reason": "No usable evidence was provided for verification.",
        }

    citations_valid, citation_reason = _validate_citations(answer, rag_context)
    if not citations_valid:
        return {
            "verified": False,
            "confidence": "LOW",
            "reason": citation_reason,
        }

    cited_evidence_ids, cited_graph_ids = _extract_citation_sets(answer)
    evidence = _format_evidence(
        rag_context,
        cited_evidence_ids=cited_evidence_ids,
        cited_graph_ids=cited_graph_ids,
    )

    if not evidence:
        return {
            "verified": False,
            "confidence": "LOW",
            "reason": "No usable evidence was provided for verification.",
        }

    answerability = rag_context.get("answerability", "ANSWERABLE")
    if answerability == "PARTIALLY_ANSWERABLE":
        rule_three = (
            "3. For this partially answerable question: Return VERIFIED: YES and CONFIDENCE: MEDIUM if "
            "the cited claims are directly supported by the retrieved evidence and the answer honestly "
            "identifies what information is missing or not documented. Return VERIFIED: NO only if the answer "
            "fabricates facts, hallucinates details, or misattributes citations."
        )
    else:
        rule_three = (
            "3. Return VERIFIED: YES for grounded answers. Return VERIFIED: NO and CONFIDENCE: LOW "
            "whenever the retrieved sources do not contain relevant information to answer the question at all, "
            "or when the draft contains fabricated claims, mixes unrelated customer/tier contexts, or misattributes citations."
        )

    verification_prompt = f"""You are MEMORA's evidence-grounding and citation-accuracy checker.
Verify that:
1. Every material factual claim, timeline, threshold, or policy rule is directly supported by the SPECIFIC [Evidence N] or [Graph Fact M] cited for that claim. Reject uncited claims or misattributed citations where a claim actually comes from a different source or uncited text, and ensure KG relationship claims cite matching [Graph Fact M] provenance.
2. The answer MUST NEVER invent unstated company policies, approval chains, figures, metrics, employee commitments, or external compliance standards (such as ISO 27001, SOC 2, HIPAA, GDPR unless explicitly stated in the retrieved evidence). If the evidence does not state it, the claim must be rejected as ungrounded.
3. Claims match the exact customer, deployment tier, person, project, numbers, and date/time context in the question, distinguishing documented facts from policy defaults or qualified inference.
{rule_three}

USER QUESTION:
{query}

RETRIEVED EVIDENCE:
{evidence}

ANSWER TO VERIFY:
{answer}

Return ONLY these three lines:
VERIFIED: YES or NO
CONFIDENCE: HIGH, MEDIUM, or LOW
REASON: one short sentence explaining the decision
"""

    try:
        generate_fn = getattr(llm_callable, "generate", None)
        if callable(generate_fn):
            try:
                result = generate_fn(
                    verification_prompt,
                    max_tokens=50,
                    temperature=0.0,
                )
            except TypeError:
                result = llm_callable(verification_prompt)
        else:
            result = llm_callable(verification_prompt)
        if not isinstance(result, str):
            result = str(result)
        result = result.strip()
    except Exception as exc:
        error_type = type(exc).__name__
        category = getattr(exc, "category", "")
        if (
            error_type == "RateLimitError"
            or category in ("rate_limit", "rate_limit_tpm", "rate_limit_rpm", "quota_exhausted")
            or "rate limit" in str(exc).lower()
        ):
            reason = (
                "Verification unavailable because the Groq rate "
                "limit was reached. The answer remains unverified."
            )
        else:
            reason = (
                f"Verification unavailable due to {error_type}. "
                "The answer remains unverified."
            )
        return {
            "verified": False,
            "confidence": "LOW",
            "reason": reason,
        }

    verified_match = re.search(
        r"(?im)^\s*(?:\*\*)?VERIFIED:?(?:\*\*)?:?\s*(?:\*\*)?(YES|NO)(?:\*\*)?\s*$",
        result,
    )
    confidence_match = re.search(
        r"(?im)^\s*(?:\*\*)?CONFIDENCE:?(?:\*\*)?:?\s*(?:\*\*)?(HIGH|MEDIUM|LOW)(?:\*\*)?\s*$",
        result,
    )
    reason_match = re.search(
        r"(?im)^\s*(?:\*\*)?REASON:?(?:\*\*)?:?\s*(?:\*\*)?(.+?)(?:\*\*)?\s*$",
        result,
    )

    if not verified_match or not confidence_match or not reason_match:
        return {
            "verified": False,
            "confidence": "LOW",
            "reason": "Invalid verification response format.",
        }

    ver_bool = verified_match.group(1).upper() == "YES"
    ver_conf = confidence_match.group(1).upper()
    if ver_bool and rag_context.get("answerability") == "PARTIALLY_ANSWERABLE":
        ver_conf = "MEDIUM"

    return {
        "verified": ver_bool,
        "confidence": ver_conf,
        "reason": reason_match.group(1).strip(),
    }
