
"""
MEMORA - Experts Module
Uses V6.2 hybrid retrieval to identify relevant experts
with verified evidence and source provenance.
"""

from hybrid_retrieval import hybrid_search


EXPERT_RELATIONSHIPS = {
    "OWNS",
    "RESPONSIBLE_FOR",
    "MANAGES",
    "REVIEWS",
    "WORKS_ON",
}


def find_experts(question):
    """
    Identify relevant expert roles using verified graph relationships.

    Returns only evidence-verified candidates.
    """

    if not question or not question.strip():
        return {
            "question": question,
            "experts": [],
            "status": "ABSTAIN",
            "message": "Please provide a valid question."
        }

    # Run the existing V6.2 retrieval pipeline
    result = hybrid_search(question.strip())

    verified_results = result.get(
        "verified_results", []
    )

    experts = []
    seen = set()

    for item in verified_results:

        relationship = str(
            item.get("relationship", "")
        ).upper()

        if relationship not in EXPERT_RELATIONSHIPS:
            continue

        expert_name = str(
            item.get("source", "")
        ).strip()

        expertise = str(
            item.get("target", "")
        ).strip()

        if not expert_name or not expertise:
            continue

        unique_key = (
            expert_name.lower(),
            relationship,
            expertise.lower()
        )

        if unique_key in seen:
            continue

        seen.add(unique_key)

        experts.append({
            "expert": expert_name,
            "relationship": relationship,
            "expertise": expertise,
            "evidence": item.get("evidence", ""),
            "source_document": item.get("title", ""),
            "source_doc_id": item.get("source_doc_id", ""),
            "source_chunk_id": item.get("source_chunk_id", ""),
            "confidence": {
                "graph_score": item.get("graph_score", 0),
                "evidence_score": item.get("evidence_score", 0),
                "direct_score": item.get("direct_score", 0),
                "question_relevance": item.get(
                    "question_relevance", 0
                )
            }
        })

    return {
        "question": question,
        "experts": experts,
        "status": "SUCCESS" if experts else "ABSTAIN",
        "message": (
            "Evidence-verified expert roles found."
            if experts
            else "No sufficiently verified expert roles found."
        )
    }


def print_experts(result):
    """Display verified expert results."""

    print("\n" + "=" * 65)
    print("MEMORA - EXPERT FINDER")
    print("=" * 65)

    print("Question:", result["question"])
    print("Status:", result["status"])
    print("Message:", result["message"])

    if not result["experts"]:
        print("\nNo verified experts found.")
        return

    for index, expert in enumerate(
        result["experts"], start=1
    ):
        print(f"\n{index}. Expert: {expert['expert']}")
        print("   Relationship:", expert["relationship"])
        print("   Expertise:", expert["expertise"])
        print("   Source:", expert["source_document"])
        print("   Document ID:", expert["source_doc_id"])
        print("   Chunk ID:", expert["source_chunk_id"])
        print("   Evidence:", expert["evidence"])


if __name__ == "__main__":

    question = (
        "Who reviews customer communications for model rollouts?"
    )

    output = find_experts(question)
    print_experts(output)
