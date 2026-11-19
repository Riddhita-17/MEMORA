"""Evidence-grounded prompt builder reusing Purvaja's workflow with KG provenance."""

from __future__ import annotations

import re
from typing import Any


_EVIDENCE_CHAR_BUDGETS = {
    1: 1800,
    2: 1600,
    3: 1500,
    4: 1400,
    5: 1200,
}

_QUERY_STOPWORDS = frozenset(
    {
        "about",
        "across",
        "and",
        "applies",
        "apply",
        "are",
        "between",
        "can",
        "could",
        "did",
        "does",
        "for",
        "from",
        "had",
        "has",
        "have",
        "how",
        "into",
        "like",
        "must",
        "should",
        "that",
        "the",
        "this",
        "under",
        "was",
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
    }
)


def _trim_word_boundary(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars].rsplit(" ", 1)[0].rstrip()
    if len(cut) < int(max_chars * 0.7):
        cut = text[:max_chars].rstrip()
    return cut


def compact_evidence_snippet(text: Any, max_chars: int, query: str = "") -> str:
    """Trim chunk content cleanly while surfacing missed query-relevant tail passages."""
    cleaned = str(text or "").strip()
    if len(cleaned) <= max_chars:
        return cleaned

    head_full = _trim_word_boundary(cleaned, max_chars)
    keywords = [
        tok
        for tok in dict.fromkeys(re.findall(r"[a-z0-9][a-z0-9\-/]{2,}", query.lower()))
        if tok not in _QUERY_STOPWORDS
    ]
    if not keywords or max_chars < 320:
        return head_full + "..."

    head_lower = head_full.lower()
    head_hits = {kw for kw in keywords if kw in head_lower}
    if len(head_hits) == len(keywords):
        return head_full + "..."

    prefix_budget = max(220, int(max_chars * 0.40))
    prefix_text = _trim_word_boundary(cleaned, prefix_budget)
    tail_budget = max_chars - len(prefix_text) - 7
    if tail_budget < 220 or len(cleaned) <= len(prefix_text) + tail_budget:
        return head_full + "..."

    prefix_hits = {kw for kw in keywords if kw in prefix_text.lower()}
    search_start = max(len(prefix_text), 1)
    max_start = max(search_start, len(cleaned) - tail_budget)
    best_slice = ""
    best_truncated = True
    best_score: tuple[int, int, int] = (-1, -1, 0)

    pos = search_start
    while pos <= max_start:
        if pos > search_start and not cleaned[pos - 1].isspace():
            next_space = cleaned.find(" ", pos, min(pos + 32, max_start + 1))
            win_start = next_space + 1 if next_space != -1 else pos
        else:
            win_start = pos
        window = _trim_word_boundary(cleaned[win_start:], tail_budget)
        window_lower = window.lower()
        combined_hits = prefix_hits | {kw for kw in keywords if kw in window_lower}
        score = (
            len(combined_hits) - len(head_hits),
            len(combined_hits),
            sum(1 for kw in keywords if kw in window_lower),
        )
        if score > best_score:
            best_score = score
            best_slice = window
            best_truncated = (win_start + len(window)) < len(cleaned)
        if pos == max_start:
            break
        pos = min(max_start, pos + 80)

    if best_score[0] > 0 and best_slice:
        suffix = "..." if best_truncated else ""
        return f"{prefix_text}\n[...]\n{best_slice}{suffix}"
    return head_full + "..."


def build_rag_prompt(rag_context: dict[str, Any]) -> str:
    """Build a compact, strictly evidence-grounded prompt uniting chunks and KG facts."""
    query = str(rag_context.get("query", "")).strip()
    sources = rag_context.get("sources", []) or []
    graph_facts = rag_context.get("graph_facts", []) or []
    graph_entities = rag_context.get("graph_entities", []) or []

    evidence_text: list[str] = []
    valid_evidence_ids: list[str] = []

    for index, source in enumerate(sources, start=1):
        if not isinstance(source, dict):
            continue

        evidence_id = str(source.get("evidence_id", f"Evidence {index}"))
        valid_evidence_ids.append(evidence_id)
        char_budget = _EVIDENCE_CHAR_BUDGETS.get(index, 450)
        snippet = compact_evidence_snippet(source.get("content", ""), char_budget, query=query)
        linked_gf = [str(g).strip() for g in (source.get("graph_fact_ids") or []) if str(g).strip()]
        gf_suffix = f" | Linked Graph Facts: {', '.join(linked_gf)}" if linked_gf else ""
        evidence_text.append(
            f"[{evidence_id}] {source.get('title', 'Unknown')}\n"
            f"Document ID: {source.get('doc_id', 'Unknown')} | Chunk ID: {source.get('chunk_id', 'Unknown')}{gf_suffix}\n"
            f"Content:\n{snippet}"
        )

    evidence_block = "\n\n".join(evidence_text).strip() or "No document evidence was retrieved."

    graph_fact_lines: list[str] = []
    valid_graph_fact_ids: list[str] = []
    for index, fact in enumerate(graph_facts[:4], start=1):
        if not isinstance(fact, dict):
            continue
        fact_id = str(fact.get("graph_fact_id") or f"Graph Fact {index}")
        valid_graph_fact_ids.append(fact_id)
        ev_note = compact_evidence_snippet(fact.get("evidence", ""), 160)
        linked_ev = str(fact.get("linked_evidence_id") or "").strip()
        linked_note = f", Matches {linked_ev}" if linked_ev else ""
        graph_fact_lines.append(
            f"[{fact_id}] {fact.get('source', 'Unknown')} --{fact.get('relationship', '')}--> "
            f"{fact.get('target', 'Unknown')} "
            f"(Relationship ID: {fact.get('relationship_id') or 'Unknown'}, "
            f"Source Entity ID: {fact.get('source_entity_id') or 'Unknown'}, "
            f"Document ID: {fact.get('source_doc_id') or 'Unknown'}, "
            f"Chunk ID: {fact.get('source_chunk_id') or 'Unknown'}{linked_note}) | {ev_note}"
        )

    graph_block = (
        "\n".join(graph_fact_lines)
        if graph_fact_lines
        else "No verified Knowledge Graph relationships matched this question."
    )

    entity_lines: list[str] = []
    for ent in graph_entities[:5]:
        if not isinstance(ent, dict):
            continue
        entity_lines.append(
            f"- {ent.get('entity_id', '')}: {ent.get('canonical_name', '')} "
            f"({ent.get('entity_type', 'UNKNOWN')})"
        )
    entities_block = "\n".join(entity_lines) if entity_lines else "None"

    evidence_ids = ", ".join(valid_evidence_ids) or "None"
    graph_fact_ids = ", ".join(valid_graph_fact_ids) or "None"

    answerability = rag_context.get("answerability", "ANSWERABLE")
    missing_aspects = rag_context.get("missing_aspects") or []
    answerability_instruction = ""
    if answerability == "PARTIALLY_ANSWERABLE":
        missing_text = "; ".join(missing_aspects) if missing_aspects else "certain specific details"
        answerability_instruction = (
            f"\nANSWERABILITY NOTICE: The retrieved evidence partially covers this query, but lacks: {missing_text}. "
            "Synthesize what is directly documented with exact citations [Evidence N], explicitly highlight the documented gaps "
            "under 'Conflicts or missing information', and do not fabricate missing details.\n"
        )

    return f"""You are MEMORA. Answer directly using ONLY the retrieved evidence and verified Knowledge Graph facts below. Never invent facts, numbers, dates, names, approvals, or credentials.{answerability_instruction}

USER QUESTION:
{query}

RETRIEVED EVIDENCE:
{evidence_block}

VERIFIED KNOWLEDGE GRAPH FACTS:
{graph_block}

MATCHED GRAPH ENTITIES:
{entities_block}

VALID EVIDENCE IDENTIFIERS: {evidence_ids}
VALID GRAPH FACT IDENTIFIERS: {graph_fact_ids}

RULES:
- Direct answers first: State the primary factual answer immediately in the first sentence or bullet (e.g. "Access to Confidential information must be reviewed at least every six months [Evidence N]"). Do not bury the key answer behind generic preamble or throat-clearing.
- Strict policy isolation: When answering questions about a specific company document or policy, draw ONLY from the retrieved evidence that belongs to that document. Never mix unrelated policies (such as Incident Classification P0-P4 severity, Vendor Procurement, or SaaS license reclamation) into answers about a specific document.
- Zero hallucination guarantee: Never invent company policies, approval chains, figures, metrics, employee responsibilities, SLAs, or unmentioned compliance frameworks (e.g. SOC 2, ISO 27001, HIPAA, GDPR unless explicitly mentioned in the retrieved evidence). If an aspect is not documented in the evidence, state that it is not documented.
- Contradictory evidence handling: If retrieved sources present conflicting statements or inconsistent guidelines, explicitly document both statements under 'Conflicts or missing information' rather than guessing or picking one arbitrarily.
- Per-claim citation accuracy: Attach inline [Evidence N] or [Graph Fact M] tags ONLY to the exact source(s) whose text directly supports that specific claim. Every single factual statement or bullet must carry at least one inline citation. Never use [Evidence 1] as a catch-all citation when a detail appears in [Evidence 2]-[Evidence 5] or [Graph Fact M]. If one source genuinely supports multiple points, cite it where applicable without forcing artificial diversity; do not cite irrelevant sources. Always write exact singular tags like [Evidence 2] [Evidence 4] or [Graph Fact 3] [Graph Fact 4] (never ranges like Evidence 1-5 or plural forms like Evidence 1 and 2 / Graph Facts 2, 3).
- Knowledge Graph claims: Cite [Graph Fact M] for relationship/ownership/review claims (and attach [Evidence N] only when retrieved chunk N also states that fact).
- Document limits & abstention: If a question asks about details NOT stated in the retrieved evidence (e.g. financial revenue, specific unmentioned roles or timeframes), explicitly state that the document does not contain this information. Never extrapolate or guess unmentioned details.
- Quality & precision: Be direct and non-repetitive. Use bullets or a concise table when comparing tiers, roles, dates, SLAs, or rules. Preserve exact names, tiers, dates, numbers, flags, and conditions. Distinguish documented facts from any qualified inference, state conflicts or missing evidence clearly, and if retrieved sources do not cover the question at all, explicitly state what is missing without inventing facts or implying the question was answered.

OUTPUT FORMAT (keep total response crisp and under 240 words):

### Answer
Direct, non-repetitive answer (bullets or compact table) with exact inline citations per claim.

### Evidence and reasoning summary
One or two concise sentences showing how the cited sources/graph facts support separate parts of the answer (do not repeat the answer bullets).

### Conflicts or missing information
Specific conflicts, version/account exceptions, or missing details, or "No material conflicts or evidence gaps identified in the retrieved sources."

### Confidence
High / Medium / Low — short evidence-based reason.
"""
