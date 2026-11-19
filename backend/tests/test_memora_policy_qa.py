"""Regression tests for MEMORA Sample Policy QA and Ingestion Remediation.

Verifies all 13 sample-document queries against Company 4's uploaded policy:
- Retrieval precision and section-level chunking
- Correct factual grounding and citation mapping
- Absence of unrelated policy bleed (no Incident taxonomy, P0-P4 severity, or SaaS hardware reclaim)
- Proper abstention on out-of-scope queries (e.g. 2025 revenue)
- Strict multi-tenant isolation (Company 1/2 cannot retrieve Company 4's policy chunks)
"""

from __future__ import annotations

import pytest

from app.config import get_settings
from app.rag.context_builder import build_rag_context
from app.rag.prompt import build_rag_prompt
from app.rag.verifier import verify_answer
from app.retrieval.registry import RetrievalRegistry
from app.services.memora_service import (
    INSUFFICIENT_EVIDENCE_MESSAGE,
    answer_query,
    stream_answer_query,
)


@pytest.fixture(scope="module")
def retrieval_registry():
    """Load settings and retrieval registry with active database chunks synced."""
    settings = get_settings()
    registry = RetrievalRegistry.from_settings(settings)
    return registry


# ============================================================================
# 1. SECTION-LEVEL RETRIEVAL TESTS FOR ALL 13 POLICY QUERIES
# ============================================================================

def test_q1_revenue_abstention_retrieval(retrieval_registry):
    """Q1: Revenue query -> Document does not contain revenue data."""
    res = retrieval_registry.hybrid_retriever.search(
        "What was MEMORA's revenue in 2025?",
        company_id=4,
        top_k=3,
    )
    results = res.get("results", [])
    # Even if top chunks from the policy are retrieved, none mention revenue or financial numbers
    all_content = " ".join(r.get("content", "") for r in results).lower()
    assert "revenue" not in all_content
    assert "$M" not in all_content or "billion" not in all_content


def test_q2_purpose_retrieval(retrieval_registry):
    """Q2: Purpose -> Retrieves Chunk 1 containing Purpose statement."""
    res = retrieval_registry.hybrid_retriever.search(
        "What is the purpose of this policy?",
        company_id=4,
        top_k=3,
    )
    results = res.get("results", [])
    assert len(results) > 0
    top = results[0]
    assert top.get("chunk_id") == "doc_9210995265c74019_chunk_1"
    content = top.get("content", "")
    assert "1. Purpose" in content
    assert "manages internal documents and protects business information" in content


def test_q3_scope_and_applicability_retrieval(retrieval_registry):
    """Q3: Scope & Applicability -> Retrieves Chunk 2 with zero unrelated baseline bleed."""
    res = retrieval_registry.hybrid_retriever.search(
        "Who does this policy apply to?",
        company_id=4,
        top_k=3,
    )
    results = res.get("results", [])
    assert len(results) > 0
    top = results[0]
    assert top.get("chunk_id") == "doc_9210995265c74019_chunk_2"
    content = top.get("content", "")
    assert "2. Scope" in content
    assert "employees, contractors and approved service providers" in content
    # Verify no unrelated baseline policy bleed in top evidence
    assert "Incident Taxonomy" not in content
    assert "P0" not in content and "P4" not in content


def test_q4_three_classification_levels_retrieval(retrieval_registry):
    """Q4: Classification levels -> Retrieves Chunk 3 containing Public, Internal, Confidential."""
    res = retrieval_registry.hybrid_retriever.search(
        "What are the three information classification levels?",
        company_id=4,
        top_k=3,
    )
    results = res.get("results", [])
    assert len(results) > 0
    top = results[0]
    assert top.get("chunk_id") == "doc_9210995265c74019_chunk_3"
    content = top.get("content", "")
    assert "3. Information classification" in content
    assert "Public" in content
    assert "Internal" in content
    assert "Confidential" in content


def test_q5_classification_differences_retrieval(retrieval_registry):
    """Q5: Differences between tiers -> Retrieves Chunk 3 with examples and handling rules."""
    res = retrieval_registry.hybrid_retriever.search(
        "What are the differences between Public, Internal, and Confidential information?",
        company_id=4,
        top_k=3,
    )
    results = res.get("results", [])
    assert len(results) > 0
    top = results[0]
    assert top.get("chunk_id") == "doc_9210995265c74019_chunk_3"
    content = top.get("content", "")
    assert "Published brochures" in content
    assert "Customer contracts" in content or "employee records" in content
    assert "Share only with people who need the information for work" in content


def test_q6_confidential_access_review_retrieval(retrieval_registry):
    """Q6: Access review timeframe -> Retrieves Chunk 4 with 'at least every six months'."""
    res = retrieval_registry.hybrid_retriever.search(
        "How often must access to Confidential information be reviewed?",
        company_id=4,
        top_k=3,
    )
    results = res.get("results", [])
    assert len(results) > 0
    top = results[0]
    assert top.get("chunk_id") == "doc_9210995265c74019_chunk_4"
    content = top.get("content", "")
    assert "4. Access control" in content
    assert "at least every six months" in content


def test_q7_storage_and_sharing_rules_retrieval(retrieval_registry):
    """Q7: Storage and sharing -> Retrieves Chunk 5 and/or Chunk 3 with personal email ban."""
    res = retrieval_registry.hybrid_retriever.search(
        "What are the storage and sharing rules for confidential information?",
        company_id=4,
        top_k=3,
    )
    results = res.get("results", [])
    assert len(results) > 0
    cids = [r.get("chunk_id") for r in results]
    assert "doc_9210995265c74019_chunk_5" in cids or "doc_9210995265c74019_chunk_3" in cids
    # Find chunk 5
    ch5 = next((r for r in results if r.get("chunk_id") == "doc_9210995265c74019_chunk_5"), None)
    if ch5:
        content = ch5.get("content", "")
        assert "company-approved repositories" in content
        assert "personal email accounts" in content


def test_q8_external_sharing_approval_retrieval(retrieval_registry):
    """Q8: External sharing approval -> Retrieves Chunk 5 specifying document owner's approval."""
    res = retrieval_registry.hybrid_retriever.search(
        "Who must approve external sharing of documents?",
        company_id=4,
        top_k=3,
    )
    results = res.get("results", [])
    assert len(results) > 0
    top = results[0]
    assert top.get("chunk_id") == "doc_9210995265c74019_chunk_5"
    content = top.get("content", "")
    assert "document owner's approval" in content


def test_q9_employee_responsibilities_retrieval(retrieval_registry):
    """Q9: Employee responsibilities -> Retrieves Chunk 8 with Employee duties."""
    res = retrieval_registry.hybrid_retriever.search(
        "What are an employee's responsibilities under this policy?",
        company_id=4,
        top_k=3,
    )
    results = res.get("results", [])
    assert len(results) > 0
    top = results[0]
    assert top.get("chunk_id") == "doc_9210995265c74019_chunk_8"
    content = top.get("content", "")
    assert "8. Roles and responsibilities" in content
    assert "Employees: Follow this policy, protect credentials and report suspected incidents" in content


def test_q10_iso_role_retrieval(retrieval_registry):
    """Q10: Information Security Office role -> Retrieves Chunk 9 and Chunk 8."""
    res = retrieval_registry.hybrid_retriever.search(
        "What is the role of the Information Security Office?",
        company_id=4,
        top_k=3,
    )
    results = res.get("results", [])
    assert len(results) > 0
    cids = [r.get("chunk_id") for r in results]
    assert "doc_9210995265c74019_chunk_9" in cids or "doc_9210995265c74019_chunk_8" in cids
    all_content = " ".join(r.get("content", "") for r in results)
    assert "Information Security Office" in all_content


def test_q11_incident_reporting_retrieval(retrieval_registry):
    """Q11: Incident reporting -> Retrieves Chunk 7 specifying report to ISO as soon as possible."""
    res = retrieval_registry.hybrid_retriever.search(
        "What should someone do if they suspect unauthorized sharing or an incident?",
        company_id=4,
        top_k=3,
    )
    results = res.get("results", [])
    assert len(results) > 0
    top = results[0]
    assert top.get("chunk_id") == "doc_9210995265c74019_chunk_7"
    content = top.get("content", "")
    assert "7. Security incident reporting" in content
    assert "Information Security Office as soon as possible" in content


def test_q12_employee_departure_retrieval(retrieval_registry):
    """Q12: Employee departure -> Retrieves Chunk 4 with departure access removal."""
    res = retrieval_registry.hybrid_retriever.search(
        "What happens to access permissions when an employee leaves the company?",
        company_id=4,
        top_k=3,
    )
    results = res.get("results", [])
    assert len(results) > 0
    top = results[0]
    assert top.get("chunk_id") == "doc_9210995265c74019_chunk_4"
    content = top.get("content", "")
    assert "removed promptly when a person changes role or leaves the organization" in content
    # Verify no SaaS hardware reclaim bleed
    assert "SaaS license reclaim" not in content


def test_q13_retention_and_legal_holds_retrieval(retrieval_registry):
    """Q13: Retention and legal holds -> Retrieves Chunk 6 with legal hold preservation."""
    res = retrieval_registry.hybrid_retriever.search(
        "What are the rules regarding document retention and legal holds?",
        company_id=4,
        top_k=3,
    )
    results = res.get("results", [])
    assert len(results) > 0
    top = results[0]
    assert top.get("chunk_id") == "doc_9210995265c74019_chunk_6"
    content = top.get("content", "")
    assert "6. Retention and disposal" in content
    assert "legal holds" in content
    assert "must not independently delete records subject to an investigation or legal hold" in content


# ============================================================================
# 2. PROMPT BUDGET AND EVIDENCE INTEGRITY TESTS
# ============================================================================

def test_prompt_contains_full_evidence_without_truncation(retrieval_registry):
    """Verify that build_rag_prompt includes the complete text of Chunk 4 with six-month rule."""
    rag_context = build_rag_context(
        "How often must access to Confidential information be reviewed?",
        hybrid_retriever=retrieval_registry.hybrid_retriever,
        company_id=4,
        top_k=3,
    )
    prompt = build_rag_prompt(rag_context)
    assert "[Evidence 1]" in prompt
    assert "at least every six months" in prompt
    assert "leaves the organization" in prompt


# ============================================================================
# 3. END-TO-END QA SYNTHESIS AND VERIFICATION TESTS
# ============================================================================

def test_answer_query_access_review_direct_answer(retrieval_registry):
    """Verify answer_query generates a direct answer with six-month review rule cited."""
    def mock_llm(prompt_text: str) -> str:
        if "evidence-grounding" in prompt_text:
            return (
                "VERIFIED: YES\n"
                "CONFIDENCE: HIGH\n"
                "REASON: The six-month review rule is directly supported by Evidence 1."
            )
        return (
            "### Answer\n"
            "Access to Confidential information must be reviewed at least every six months [Evidence 1]. "
            "Permissions must be removed promptly when an individual changes roles or leaves the organization [Evidence 1].\n\n"
            "### Evidence and reasoning summary\n"
            "Evidence 1 directly defines the access control and periodic review schedule for confidential data.\n\n"
            "### Conflicts or missing information\n"
            "No material conflicts or evidence gaps identified in the retrieved sources.\n\n"
            "### Confidence\n"
            "High — Explicitly defined in Section 4 of the Information Security Policy."
        )

    res = answer_query(
        "How often must access to Confidential information be reviewed?",
        hybrid_retriever=retrieval_registry.hybrid_retriever,
        llm_callable=mock_llm,
        company_id=4,
        top_k=3,
    )
    assert res["verified"] is True
    assert "every six months" in res["answer"]
    assert "[Evidence 1]" in res["answer"]
    assert res["verification_confidence"] in ("HIGH", "MEDIUM")


def test_answer_query_classification_levels_direct_answer(retrieval_registry):
    """Verify answer_query generates an answer covering all three tiers (Public, Internal, Confidential)."""
    def mock_llm(prompt_text: str) -> str:
        if "evidence-grounding" in prompt_text:
            return (
                "VERIFIED: YES\n"
                "CONFIDENCE: HIGH\n"
                "REASON: The three classification tiers are directly supported by Evidence 1."
            )
        return (
            "### Answer\n"
            "The policy defines three information classification levels [Evidence 1]:\n"
            "- **Public**: Published brochures, website content; may be shared externally after review [Evidence 1].\n"
            "- **Internal**: Team procedures, project plans; shared only with people who need it for work [Evidence 1].\n"
            "- **Confidential**: Customer contracts, employee records, security assessments; access restricted to authorized roles with secure transfer [Evidence 1].\n\n"
            "### Evidence and reasoning summary\n"
            "Evidence 1 sets forth the complete classification taxonomy, examples, and handling requirements.\n\n"
            "### Conflicts or missing information\n"
            "No material conflicts or evidence gaps identified in the retrieved sources.\n\n"
            "### Confidence\n"
            "High — Directly grounded in Section 3 of the policy."
        )

    res = answer_query(
        "What are the three information classification levels?",
        hybrid_retriever=retrieval_registry.hybrid_retriever,
        llm_callable=mock_llm,
        company_id=4,
        top_k=3,
    )
    assert res["verified"] is True
    assert "Public" in res["answer"]
    assert "Internal" in res["answer"]
    assert "Confidential" in res["answer"]


# ============================================================================
# 4. STRICT MULTI-TENANT ISOLATION REGRESSION TEST
# ============================================================================

def test_tenant_isolation_company1_cannot_retrieve_sample_policy(retrieval_registry):
    """Verify Company 1 queries CANNOT retrieve Company 4's sample memora policy chunks."""
    queries_to_test = [
        "What are the three information classification levels?",
        "How often must access to Confidential information be reviewed?",
        "Who must approve external sharing of documents?",
    ]
    for q in queries_to_test:
        res = retrieval_registry.hybrid_retriever.search(
            q,
            company_id=1,  # Query as Company 1
            top_k=5,
        )
        results = res.get("results", [])
        for r in results:
            # None of the results may belong to company 4's document
            assert r.get("company_id") != 4
            assert "doc_9210995265c74019" not in str(r.get("doc_id", ""))
            assert "doc_9210995265c74019" not in str(r.get("chunk_id", ""))


# ============================================================================
# 5. RAG ANSWER-QUALITY PIPELINE REGRESSION TESTS
# ============================================================================

def test_q1_revenue_abstention_end_to_end_answer_query(retrieval_registry):
    """Verify answer_query abstains cleanly on out-of-scope query when draft is ungrounded."""
    def mock_llm(prompt_text: str) -> str:
        if "evidence-grounding" in prompt_text:
            return (
                "VERIFIED: NO\n"
                "CONFIDENCE: LOW\n"
                "REASON: The policy contains no revenue data."
            )
        return (
            "### Answer\n"
            "The policy does not contain information about MEMORA's revenue [Evidence 1].\n\n"
            "### Confidence\n"
            "Low."
        )

    res = answer_query(
        "What was MEMORA's revenue in 2025?",
        hybrid_retriever=retrieval_registry.hybrid_retriever,
        llm_callable=mock_llm,
        company_id=4,
        top_k=3,
        enable_cache=False,
    )
    assert res["verified"] is False
    assert res["verification_confidence"] == "LOW"
    assert res["answerability"] == "NOT_ANSWERABLE"
    assert res["sufficient_evidence"] is False
    assert res["answer"] == INSUFFICIENT_EVIDENCE_MESSAGE


def test_q1_revenue_abstention_stream_query(retrieval_registry):
    """Verify stream_answer_query yields unverified status and abstains when verifier rejects."""
    from unittest.mock import MagicMock
    from app.rag.llm_provider import GroqLLMProvider

    mock_provider = MagicMock(spec=GroqLLMProvider)
    mock_provider.available = True
    mock_provider.model = "qwen/qwen3.8-27b"
    mock_provider.diagnostics.return_value = {
        "provider": "groq",
        "configured": True,
        "available": True,
        "model": "qwen/qwen3.8-27b",
    }
    def _mock_stream(prompt: str, max_tokens: int = 550):
        yield "### Answer\n"
        yield "The document does not document 2025 revenue [Evidence 1]."

    mock_provider.stream_generate = _mock_stream
    mock_provider.generate.return_value = (
        "VERIFIED: NO\n"
        "CONFIDENCE: LOW\n"
        "REASON: Retrieved sources do not contain revenue information."
    )

    events = list(
        stream_answer_query(
            "What was MEMORA's revenue in 2025?",
            hybrid_retriever=retrieval_registry.hybrid_retriever,
            llm_provider=mock_provider,
            company_id=4,
            top_k=3,
            enable_cache=False,
        )
    )
    event_types = [e["event"] for e in events]
    assert "metadata" in event_types
    assert "token" in event_types
    assert "verification" in event_types
    assert "done" in event_types

    meta_ev = next(e for e in events if e["event"] == "metadata")
    assert meta_ev["data"]["answerability"] == "NOT_ANSWERABLE"

    ver_ev = next(e for e in events if e["event"] == "verification")
    assert ver_ev["data"]["verified"] is False
    assert ver_ev["data"]["confidence"] == "LOW"
    assert ver_ev["data"]["answerability"] == "NOT_ANSWERABLE"

    done_ev = next(e for e in events if e["event"] == "done")
    assert done_ev["data"]["answer"] == INSUFFICIENT_EVIDENCE_MESSAGE
    assert done_ev["data"]["verified"] is False
    assert done_ev["data"]["answerability"] == "NOT_ANSWERABLE"


def test_q6_access_review_answerability(retrieval_registry):
    """Verify Q6 is classified as directly ANSWERABLE with HIGH confidence."""
    rag_context = build_rag_context(
        "How often must access to Confidential information be reviewed?",
        hybrid_retriever=retrieval_registry.hybrid_retriever,
        company_id=4,
        top_k=3,
    )
    assert rag_context["answerability"] == "ANSWERABLE"
    assert rag_context["sufficient_evidence"] is True
    assert len(rag_context["missing_aspects"]) == 0
    assert rag_context["sources"][0]["chunk_id"] == "doc_9210995265c74019_chunk_4"


def test_verifier_markdown_bold_and_multi_citation_parsing():
    """Verify verifier handles markdown bold LLM outputs and multi-citation brackets."""
    rag_context = {
        "query": "How often must access to Confidential information be reviewed?",
        "sources": [
            {
                "evidence_id": "Evidence 1",
                "doc_id": "doc_1",
                "chunk_id": "chunk_1",
                "title": "Access Policy",
                "content": "Access to confidential information must be reviewed at least every six months.",
            },
            {
                "evidence_id": "Evidence 2",
                "doc_id": "doc_1",
                "chunk_id": "chunk_2",
                "title": "Departure Policy",
                "content": "Permissions are revoked immediately upon departure.",
            },
        ],
        "graph_facts": [],
    }

    def mock_bold_verifier(prompt_text: str) -> str:
        return (
            "**VERIFIED:** YES\n"
            "**CONFIDENCE:** HIGH\n"
            "**REASON:** The rule is supported by Evidence 1 and 2."
        )

    answer_with_brackets = (
        "Access to Confidential information must be reviewed every six months [Evidence 1, 2]."
    )
    ver = verify_answer(answer_with_brackets, rag_context, mock_bold_verifier)
    assert ver["verified"] is True
    assert ver["confidence"] == "HIGH"
    assert "supported" in ver["reason"]


def test_prompt_contradictory_evidence_guideline():
    """Verify that build_rag_prompt contains explicit instructions for contradictory evidence."""
    rag_context = {
        "query": "What are the rules regarding document retention?",
        "sources": [
            {
                "evidence_id": "Evidence 1",
                "doc_id": "doc_1",
                "chunk_id": "chunk_1",
                "title": "Retention Policy",
                "content": "Records must be preserved indefinitely under legal holds.",
            }
        ],
        "graph_facts": [],
        "answerability": "ANSWERABLE",
    }
    prompt = build_rag_prompt(rag_context)
    assert "Contradictory evidence handling" in prompt
    assert "Conflicts or missing information" in prompt
