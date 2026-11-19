"""Unified Risks service combining rule-based triage, scoring, and provenance traceability."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

import pandas as pd

from app.services.corpus_utils import (
    build_accepted_kg_doc_index,
    clean_text,
    find_matching_chunk_id,
    get_document_text,
    normalize_content,
    normalize_key,
)

if TYPE_CHECKING:
    from app.retrieval.graph_store import KnowledgeGraphStore

# ============================================================
# 1. RISK SIGNAL DETECTION & EXCLUSIONS (Purvaja + Riddhita)
# ============================================================

RISK_SIGNALS = [
    r"\boom\b",
    r"\boutage\b",
    r"\b5xx\b",
    r"\b429\b",
    r"\b503\b",
    r"\b4xx\b",
    r"\blatency\b",
    r"\bthroughput\b",
    r"\btimeout\b",
    r"\bttft\b",
    r"\bfragmentation\b",
    r"\ballocation failure\b",
    r"\beviction\b",
    r"\bqueue buildup\b",
    r"\brequest shedding\b",
    r"\bautoscaling instability\b",
    r"\bnondeterminism\b",
    r"\bservice unavailable\b",
    r"\bstreaming disconnect\b",
    r"\bstream reset\b",
    r"\bconnection reset\b",
    r"\btruncation\b",
    r"\bincorrectness\b",
    r"\bdata loss\b",
    r"\bquality regression\b",
    r"\bresource pressure\b",
    r"\bcapacity constraint\b",
    r"\boverload\b",
    r"\bslo\b",
]

RISK_REGEX = re.compile("|".join(RISK_SIGNALS), re.IGNORECASE)

RISK_STATE_PATTERN = re.compile(
    r"\b("
    r"risk|risk of|failure|failures|failed|failing|fail|outage|outages|degradation|degraded|"
    r"degrade|unavailable|disconnect|disconnects|reset|resets|timeout|timeouts|"
    r"spike|spiked|spikes|shedding|dropped|drops|eviction|evictions|corrupt|corruption|"
    r"incorrect|incorrectness|regression|instability|overload|overloaded|exhausted|"
    r"exhaustion|breach|breached|violated|violation|blocked|stalled|stall|bottleneck|"
    r"saturation|saturated|cannot|unable to|error rate|causes|caused by|results in|"
    r"leads to|triggers|triggered by|under pressure|exceeded|exceeds|dropped below"
    r")\b",
    re.IGNORECASE,
)

NON_RISK_PATTERN = re.compile(
    r"\b("
    r"checklist|definition|template|overview|glossary|appendix|example|"
    r"when to use|what to capture|how to|agenda|meeting notes|sign-off|"
    r"owner:|reviewer:|contact:|escalation owner:|table of contents|"
    r"step \d+|phase \d+|t-\d+|next steps|action items"
    r")\b",
    re.IGNORECASE,
)

NON_RISK_START_PATTERN = re.compile(
    r"^(?:"
    r"define\b|identify\b|document\b|ensure\b|verify\b|confirm\b|collect\b|"
    r"capture\b|check\b|validate\b|monitor\b|notify\b|escalate\b|share\b|"
    r"include\b|follow\b|assign\b|schedule\b|run\b|test\b|review\b|"
    r"send\b|record\b|maintain\b|keep\b|use\b|avoid\b|update\b|establish\b|"
    r"configure\b|apply\b|enable\b|disable\b|set\b|add\b|remove\b|open\b|"
    r"close\b|track\b|inspect\b|attach\b|link\b|clarify\b|confirm whether\b|"
    r"when documenting\b|before rollout\b|after mitigation\b|during incident\b|"
    r"to reduce risk\b|to prevent\b|for each\b|note:|example:|tip:|"
    r"goal:|purpose:|scope:|prerequisite:|prerequisites:|criteria:|expected:"
    r")",
    re.IGNORECASE,
)

NON_RISK_DEFINITION_PATTERN = re.compile(
    r"\b(?:"
    r"means\b|refers to\b|is defined as\b|defined as\b|represents\b|"
    r"is measured by\b|measured as\b|calculated as\b|format:|example:"
    r")\b",
    re.IGNORECASE,
)

SUCCESS_VALIDATION_PATTERN = re.compile(
    r"\b(?:"
    r"completed successfully|passed successfully|verified clean|all checks passed|"
    r"zero errors|no regressions|healthy state|within target|target met|"
    r"slo met|restored to normal|resolved without|no customer impact"
    r")\b",
    re.IGNORECASE,
)

TEMPLATE_PATTERN = re.compile(
    r"(<[^>]+>|\[[^\]]*(?:tbd|todo|insert|placeholder|name|date|link)[^\]]*\]|\btbd\b|\btodo\b)",
    re.IGNORECASE,
)

PROCEDURE_STARTS = (
    "check ", "verify ", "confirm ", "collect ", "run ", "inspect ",
    "review ", "ensure ", "open ", "page ", "notify ", "send ", "ask ",
    "apply ", "enable ", "disable ", "set ", "increase ", "reduce ",
    "restart ", "rollback ", "drain ", "cordon ", "uncordon ", "avoid ",
    "escalate ", "monitor ", "log ", "capture ", "record ", "share ",
    "update ", "assign ", "attach ", "document ", "create ", "add ",
    "remove ", "keep ", "use ", "follow ", "select ", "choose ",
)

PROCEDURE_IF_STARTS = (
    "if ", "when ", "while ", "once ", "after ", "before ", "during ",
)

CATEGORY_RULES = {
    "Infrastructure & Memory": [
        "oom", "memory", "allocator", "fragmentation", "gpu",
        "kernel", "eviction", "allocation failure", "resource pressure",
    ],
    "Service Reliability": [
        "outage", "5xx", "429", "503", "4xx", "availability",
        "request shedding", "service unavailable",
        "streaming disconnect", "stream reset", "connection reset",
        "truncation", "tls session",
    ],
    "Performance & Latency": [
        "latency", "throughput", "timeout", "ttft", "performance",
        "queue buildup", "autoscaling instability", "overload",
        "capacity constraint",
    ],
    "Model Quality & Evaluation": [
        "evaluation", "eval", "model quality", "nondeterminism",
        "bleu", "output hashes differ", "incorrectness",
        "quality regression",
    ],
    "Customer Impact": [
        "customer", "slo", "business impact", "production impact",
        "data loss",
    ],
}

# Preserved from Riddhita KG memora/reasoning/risks.py
RISK_KEYWORDS: dict[str, list[str]] = {
    "SECURITY": [
        "security", "vulnerability", "unauthorized", "breach", "credential",
        "token", "leak", "access control", "tls",
    ],
    "CAPACITY": [
        "capacity", "quota", "limit", "exhaustion", "saturation",
        "resource pressure", "overload", "oom", "memory",
    ],
    "DEPLOYMENT": [
        "deployment", "upgrade", "rollback", "downtime", "failure",
        "migration", "outage", "timeout",
    ],
    "COMPLIANCE": [
        "compliance", "audit", "policy", "violation", "slo",
        "legal", "regulatory", "privacy", "data loss",
    ],
    "AVAILABILITY": [
        "availability", "reliability", "disconnect", "unavailable",
        "5xx", "503", "429", "stream reset", "request shedding",
    ],
}


def classify_domain_risk(text: str) -> str:
    """Classify text into Riddhita's risk domain taxonomy."""
    lowered = text.lower()
    for category, keywords in RISK_KEYWORDS.items():
        if any(keyword in lowered for keyword in keywords):
            return category
    return "GENERAL"


def calculate_risk_score(impact: int, complexity: int, environment_sensitivity: int) -> int:
    """Calculate heuristic risk score from impact, complexity, and environment sensitivity (1..3)."""
    return impact * 2 + complexity + environment_sensitivity


def get_risk_tier(score: int) -> str:
    """Map integer risk score onto LOW / MEDIUM / HIGH tiers."""
    if score >= 8:
        return "HIGH"
    if score >= 5:
        return "MEDIUM"
    return "LOW"


def get_risk_safeguards(tier: str) -> list[str]:
    """Return recommended safeguards for a risk tier."""
    if tier == "HIGH":
        return [
            "Require full pre-change validation",
            "Prepare and verify rollback plan",
            "Assign Incident Commander and SME oversight",
            "Monitor closely during execution",
        ]
    if tier == "MEDIUM":
        return [
            "Perform standard operational verification",
            "Ensure owner sign-off before execution",
        ]
    return ["Follow standard documented operational procedure"]


def is_procedural(line: str) -> bool:
    """Identify procedural instructions, headers, checklists, or fragments that are not risks."""
    text = clean_text(line).casefold()

    previous = None
    while text != previous:
        previous = text
        text = re.sub(r"^\s*(?:[-•*]+)\s*", "", text)
        text = re.sub(r"^\s*\d+[.)]\s*", "", text)
        text = text.replace("**", "").strip()

    if len(text) < 40:
        return True

    if re.fullmatch(r"`?#[a-z0-9_-]+`?", text):
        return True
    if re.fullmatch(r"(?:slack channel|channel)\s*:\s*`?#[a-z0-9_-]+`?", text):
        return True
    if text.count("|") >= 2 or text.endswith(":"):
        return True
    if re.search(r"\b(?:and|or)\s*$", text):
        return True

    if re.match(
        r"^(?:"
        r"symptoms?\b|serving runtime\s*:|runtime/gateway/serving\s*:|"
        r"dedicated throughput slo guarantees?\b|stability window monitoring\b|"
        r"any correlated symptoms\b|premium\s*:?\s*written throughput commitment\b|"
        r"root cause category\b|metrics?\s*:|sampling\s*:|error budget\s*:|"
        r"this playbook defines\b|this page documents\b|this document describes\b|"
        r"the purpose of this\b|what is\b|"
        r"if the customer is under-driving load\b|customer sees lower throughput than\b|"
        r"premium\s*:.*credit review is standard\b"
        r")",
        text,
    ):
        return True

    if re.match(r"^p[0-3]\s*:", text) and re.search(
        r"\b(page|notify|start rca|escalate|mitigation steps|consider traffic switch)\b",
        text,
    ):
        return True

    if re.match(
        r"^(?:"
        r"sre to keep watch\b|keep watch\b|monitor for\b|page (?:se|sre|infra)\b|"
        r"notify applied ml\b|start rca\b|ask customer\b|contact customer\b|collect customer\b|"
        r"repeated lines indicating\b|client-side request timeout\s*\(|"
        r"gateway timeout\s*\(http\s*504\)\s*in some cases\b|determine if this is expected\b|"
        r"if enterprise traffic is repeatedly hitting\b.*\bcoordinate with\b"
        r")",
        text,
    ):
        return True

    if re.fullmatch(r"(?:any correlated symptoms|symptoms)\s*\([^)]*\)", text):
        return True

    if (
        NON_RISK_START_PATTERN.search(text)
        or NON_RISK_PATTERN.search(text)
        or NON_RISK_DEFINITION_PATTERN.search(text)
        or TEMPLATE_PATTERN.search(text)
        or SUCCESS_VALIDATION_PATTERN.search(text)
    ):
        return True

    if text.startswith(PROCEDURE_STARTS) and not text.startswith("increase in "):
        return True
    if text.startswith(PROCEDURE_IF_STARTS):
        return True
    if re.match(r"^(?:assert\b|validate\b|validation\b|test(?:ing)?\b|expected result\b)", text):
        return True

    return False


def is_risk_candidate(line: str) -> bool:
    """Return True if line states a technical risk paired with adverse state or causal evidence."""
    text = clean_text(line)
    if not text:
        return False
    if not RISK_REGEX.search(text):
        return False
    if not RISK_STATE_PATTERN.search(text):
        return False
    return not is_procedural(text)


def classify_category(text: str) -> str:
    """Map risk text to Purvaja's operational category labels."""
    lowered = text.casefold()
    for category, keywords in CATEGORY_RULES.items():
        if any(keyword in lowered for keyword in keywords):
            return category
    return "Operational Risk"


def extract_severity(text: str) -> str | None:
    """Extract normalized SEV-0..SEV-3 marker if present in text."""
    match = re.search(r"\b(SEV[- ]?[0-3])\b", text, re.IGNORECASE)
    if not match:
        return None
    return match.group(1).upper().replace(" ", "-")


def extract_impact(lines: list[str]) -> list[str]:
    """Extract adjacent impact clauses for a risk candidate."""
    keywords = (
        "customer impact", "production impact", "request shedding",
        "service degradation", "latency", "timeout", "outage", "oom",
        "error rate", "throughput", "data loss", "slow decode",
        "queue buildup", "unavailable", "stream reset", "disconnect",
        "resource pressure", "fragmentation", "corruption",
    )
    results: list[str] = []
    for line in lines:
        cleaned = clean_text(line)
        if not cleaned or is_procedural(cleaned):
            continue
        if any(word in cleaned.casefold() for word in keywords) and cleaned not in results:
            results.append(cleaned)
    return results[:4]


def extract_mitigation(lines: list[str]) -> list[str]:
    """Extract adjacent documented mitigation/workaround statements for a risk candidate."""
    keywords = (
        "mitigation", "rollback", "workaround", "reduce compaction",
        "enable eviction", "disable compaction", "kill-switch",
        "backpressure", "fail over", "tune", "rate-limit",
        "route switch", "retry", "backoff", "traffic shift",
        "model fallback",
    )
    results: list[str] = []
    for line in lines:
        cleaned = clean_text(line)
        if not cleaned or is_procedural(cleaned):
            continue
        if any(word in cleaned.casefold() for word in keywords) and cleaned not in results:
            results.append(cleaned)
    return results[:4]


def assess_risk_priority(
    statement: str,
    evidence: str,
    severity: str | None,
) -> dict[str, Any]:
    """Transparent heuristic evidence-based risk prioritization (never ML probability)."""
    text = f"{statement} {evidence}".casefold()
    reasons: list[str] = []

    severity_map = {"SEV-0": 5, "SEV-1": 5, "SEV-2": 4, "SEV-3": 3}
    normalized_severity = (severity or "").upper().replace(" ", "-")
    if normalized_severity in severity_map:
        severity_score = severity_map[normalized_severity]
        reasons.append(f"Severity {normalized_severity} maps to {severity_score}/5.")
    elif re.search(
        r"\b(data loss|memory corruption|security breach|complete outage|customer data)\b",
        text,
    ):
        severity_score = 5
        reasons.append("Evidence contains a potentially severe data, security, or outage impact.")
    elif re.search(
        r"\b(outage|unavailable|request shedding|service degradation|production impact|customer impact)\b",
        text,
    ):
        severity_score = 4
        reasons.append("Evidence describes service or production impact.")
    elif re.search(
        r"\b(error rate|5xx|429|503|timeout|latency|throughput|oom|resource pressure)\b",
        text,
    ):
        severity_score = 3
        reasons.append("Evidence describes a technical reliability or performance condition.")
    else:
        severity_score = 3
        reasons.append("Severity is not explicit; neutral 3/5 was used.")

    if re.search(
        r"\b(repeated|recurring|recurrently|repeatedly|persistent|sustained|continuous|keeps? failing|retry storm)\b",
        text,
    ):
        likelihood_score = 5
        reasons.append("Evidence uses repeated, persistent, or sustained-condition language.")
    elif re.search(
        r"\b(observed|reported|detected|experienced|occurred|caused|resulted in|failed|crashed|spiked|breach)\b",
        text,
    ):
        likelihood_score = 4
        reasons.append("Evidence describes an observed or reported adverse condition.")
    elif re.search(
        r"\b(risk of|may cause|could cause|potentially|if .* occurs|when .* occurs)\b",
        text,
    ):
        likelihood_score = 2
        reasons.append("Evidence describes a conditional or potential condition, not recurrence.")
    else:
        likelihood_score = 3
        reasons.append("Frequency is not explicit; neutral 3/5 was used.")

    if re.search(
        r"\b(data loss|memory corruption|customer data|security breach|complete outage|all requests fail)\b",
        text,
    ):
        impact_score = 5
        reasons.append("Evidence indicates possible data, security, or broad service impact.")
    elif re.search(
        r"\b(customer|production|service outage|unavailable|request shedding|slo breach|availability)\b",
        text,
    ):
        impact_score = 4
        reasons.append("Evidence connects the condition to customer, production, or service availability.")
    elif re.search(
        r"\b(latency|timeout|throughput|error rate|5xx|429|503|oom|gpu|queue|capacity)\b",
        text,
    ):
        impact_score = 3
        reasons.append("Evidence identifies a technical operational impact.")
    else:
        impact_score = 2
        reasons.append("No direct customer or production impact is explicit in the retrieved evidence.")

    weighted = (severity_score * 0.40 + likelihood_score * 0.35 + impact_score * 0.25) * 20
    score = int(round(weighted))
    if score >= 80:
        level = "Critical"
    elif score >= 65:
        level = "High"
    elif score >= 45:
        level = "Medium"
    else:
        level = "Low"

    return {
        "priority_score": score,
        "priority_level": level,
        "score_breakdown": {
            "severity": severity_score,
            "likelihood": likelihood_score,
            "knowledge_impact": impact_score,
            "weights": {"severity": 0.40, "likelihood": 0.35, "knowledge_impact": 0.25},
        },
        "priority_reason": " ".join(reasons),
        "scoring_method": "Heuristic evidence-based triage; not a probability or ML prediction.",
    }


def build_risks_catalog(
    cleaned_docs_df: pd.DataFrame,
    *,
    chunks_df: pd.DataFrame | None = None,
    kg_store: KnowledgeGraphStore | None = None,
) -> list[dict[str, Any]]:
    """Extract prioritized risk signals over deduplicated documents with full provenance."""
    entities_by_doc, rels_by_doc, _ = build_accepted_kg_doc_index(kg_store)
    risks: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    for _, row in cleaned_docs_df.iterrows():
        title = clean_text(row.get("title", "")) or "Untitled document"
        content = normalize_content(get_document_text(row.get("content", "")))
        if not content.strip():
            continue

        source_type = clean_text(row.get("source_type", ""))
        doc_id = clean_text(row.get("doc_id", ""))

        raw_parts = re.split(
            r'(?<=[.!?])["”’\')\]]?\s+|[\r\n]+|(?=\s*[-•]\s)|(?<=["”’])\s*\|\s*',
            content,
        )
        lines = [clean_text(part) for part in raw_parts if clean_text(part)]

        for index, line in enumerate(lines):
            if not is_risk_candidate(line):
                continue

            statement = clean_text(line)
            key = (doc_id, normalize_key(statement))
            if key in seen:
                continue
            seen.add(key)

            start = max(0, index - 1)
            end = min(len(lines), index + 2)
            evidence_lines = lines[start:end]
            evidence = clean_text(" ".join(evidence_lines))

            severity = extract_severity(evidence)
            priority = assess_risk_priority(statement, evidence, severity)
            chunk_id = find_matching_chunk_id(chunks_df, doc_id, statement)
            domain_category = classify_domain_risk(f"{title} {evidence}")
            triage_tier = get_risk_tier(max(4, min(10, int(round(priority["priority_score"] / 10)))))

            risks.append(
                {
                    "id": f"RISK-{len(risks) + 1:04d}",
                    "title": title,
                    "risk": statement,
                    "category": classify_category(f"{title} {evidence}"),
                    "domain_category": domain_category,
                    "severity": severity,
                    "status": "Documented potential risk",
                    "impact": extract_impact(evidence_lines),
                    "mitigation": extract_mitigation(evidence_lines),
                    "owner": None,
                    "evidence": evidence,
                    "source_type": source_type or None,
                    "doc_id": doc_id,
                    "chunk_id": chunk_id,
                    "linked_entity_ids": entities_by_doc.get(doc_id, []),
                    "linked_relationship_ids": rels_by_doc.get(doc_id, []),
                    "risk_tier": triage_tier,
                    "safeguards": get_risk_safeguards(triage_tier),
                    **priority,
                }
            )

    return risks


def filter_risks_catalog(
    risks: list[dict[str, Any]],
    *,
    query: str | None = None,
    category: str | None = None,
    priority_level: str | None = None,
) -> list[dict[str, Any]]:
    """Filter cached risk records by free-text query, category, and/or priority level."""
    filtered = risks

    clean_cat = clean_text(category)
    if clean_cat and clean_cat.casefold() != "all":
        filtered = [
            item
            for item in filtered
            if str(item.get("category", "")).casefold() == clean_cat.casefold()
        ]

    clean_prio = clean_text(priority_level)
    if clean_prio and clean_prio.casefold() != "all":
        filtered = [
            item
            for item in filtered
            if str(item.get("priority_level", "")).casefold() == clean_prio.casefold()
        ]

    clean_q = clean_text(query).casefold()
    if clean_q:
        matched: list[dict[str, Any]] = []
        for item in filtered:
            haystack = " ".join(
                [
                    str(item.get("id") or ""),
                    str(item.get("title") or ""),
                    str(item.get("risk") or ""),
                    str(item.get("category") or ""),
                    str(item.get("domain_category") or ""),
                    str(item.get("severity") or ""),
                    str(item.get("status") or ""),
                    str(item.get("evidence") or ""),
                    str(item.get("source_type") or ""),
                    str(item.get("doc_id") or ""),
                    str(item.get("chunk_id") or ""),
                    " ".join(str(v) for v in (item.get("mitigation") or [])),
                ]
            ).casefold()
            if clean_q in haystack:
                matched.append(item)
        filtered = matched

    return filtered
