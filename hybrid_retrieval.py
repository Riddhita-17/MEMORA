# ============================================================
# MEMORA HYBRID RETRIEVAL V6.2
# Evidence Verification + Graph + Vector + RAG
# Question-Aware Relationship Ranking
# ============================================================

import os
import re
import numpy as np
import pandas as pd
import faiss

from sentence_transformers import SentenceTransformer
from neo4j import GraphDatabase


# ============================================================
# 1. PATHS & CONFIGURATION
# ============================================================

BASE_DIR = r"C:\Users\Riddhita R Tingare\OneDrive\Desktop\MEMORA"
DATA_DIR = os.path.join(BASE_DIR, "data")

CHUNKS_FILE = os.path.join(DATA_DIR, "MEMORA_chunks.parquet")
FAISS_INDEX_FILE = os.path.join(DATA_DIR, "MEMORA_faiss.index")
FAISS_MAPPING_FILE = os.path.join(DATA_DIR, "MEMORA_faiss_mapping.csv")

NEO4J_URI = "neo4j://127.0.0.1:7687"
NEO4J_USER = "neo4j"

# IMPORTANT:
# Put your CURRENT Neo4j password here.
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "")

NEO4J_DATABASE = "neo4j"

EMBEDDING_MODEL = "all-MiniLM-L6-v2"

VECTOR_TOP_K = 15
GRAPH_TOP_K = 15
FINAL_TOP_K = 10


# ============================================================
# 2. ENTITY ALIASES
# ============================================================

ENTITY_ALIASES = {

    "csm": [
        "csm",
        "customer success",
        "customer success manager",
        "customer success lead",
        "enterprise cs lead",
        "csem"
    ],

    "customer success": [
        "customer success",
        "customer success manager",
        "customer success lead",
        "csm",
        "csem",
        "enterprise cs lead"
    ],

    "support": [
        "support",
        "support team",
        "support lead",
        "support on duty"
    ],

    "incident commander": [
        "incident commander",
        "incident commander ic",
        "ic"
    ],

    "sre": [
        "sre",
        "sre on call",
        "sre oncall"
    ],

    "customer": [
        "customer",
        "customers",
        "customer team",
        "customer organization"
    ],

    "product manager for inference": [
        "product manager for inference",
        "inference product manager"
    ],

    "security": [
        "security",
        "security team"
    ]}


# ============================================================
# 3. CONCEPT SYNONYMS
# ============================================================

CONCEPT_SYNONYMS = {

    "communication": [
        "communication",
        "communications",
        "comms",
        "outreach",
        "customer communication",
        "customer communications"
    ],

    "updates": [
        "update",
        "updates",
        "customer update",
        "customer updates",
        "status update",
        "status updates"
    ],

    "customer": [
        "customer",
        "customers",
        "customer team",
        "enterprise customer",
        "customer account"
    ],

    "account": [
        "account",
        "accounts",
        "customer account",
        "customer accounts"
    ],

    "private": [
        "private",
        "private deployment",
        "private deployments",
        "private account",
        "private accounts"
    ],

    "dedicated": [
        "dedicated",
        "dedicated customer",
        "dedicated customers",
        "dedicated deployment",
        "dedicated deployments",
        "dedicated account",
        "dedicated accounts"
    ],

    "enterprise": [
        "enterprise",
        "enterprise customer",
        "enterprise customers",
        "enterprise account",
        "enterprise accounts"
    ]
}


# ============================================================
# 4. RELATIONSHIP KEYWORDS
# ============================================================

RELATIONSHIP_KEYWORDS = {

    "OWNS": [
        "owns",
        "own",
        "owner",
        "responsible for"
    ],

    "RESPONSIBLE_FOR": [
        "responsible for",
        "responsibility"
    ],

    "MANAGES": [
        "manages",
        "manage",
        "management"
    ],

    "WORKS_ON": [
        "works on",
        "working on"
    ],

    "REVIEWS": [
        "review",
        "reviews",
        "reviewed",
        "reviewing"
    ]
}


# ============================================================
# 5. TEXT NORMALIZATION
# ============================================================

def normalize_text(text):

    if text is None:
        return ""

    text = str(text).lower()

    text = re.sub(r"[^a-z0-9\s\-]", " ", text)

    text = re.sub(r"\s+", " ", text)

    return text.strip()


# ============================================================
# 6. QUESTION TOPIC DETECTION
# ============================================================

def detect_question_topics(question):

    q = normalize_text(question)

    topics = set()

    if any(
        word in q
        for word in [
            "communication",
            "communications",
            "comms",
            "outreach",
            "customer updates",
            "customer update"
        ]
    ):
        topics.add("CUSTOMER_COMMUNICATION")

    if any(
        word in q
        for word in [
            "private account",
            "private accounts",
            "private",
            "dedicated account",
            "dedicated accounts",
            "dedicated",
            "enterprise account",
            "enterprise accounts",
            "enterprise"
        ]
    ):
        topics.add("PRIVATE_ACCOUNT")

    if any(
        word in q
        for word in [
            "responsible",
            "responsibility",
            "owner",
            "owns",
            "who handles",
            "who manages"
        ]
    ):
        topics.add("RESPONSIBILITY")

    return topics


# ============================================================
# 7. TARGET CONCEPT EXTRACTION
# ============================================================

def extract_target_concepts(target):

    target = normalize_text(target)

    concepts = set()

    for concept, synonyms in CONCEPT_SYNONYMS.items():

        for synonym in synonyms:

            synonym = normalize_text(synonym)

            if synonym and synonym in target:
                concepts.add(concept)
                break

    # Fallback: if no predefined concept matches,
    # use the target phrase itself.
    if not concepts and target:
        concepts.add(target)

    return concepts


# ============================================================
# 8. TARGET CONCEPT MATCHING
# ============================================================

def calculate_target_concept_match(target, sentence):

    target_concepts = extract_target_concepts(target)
    sentence = normalize_text(sentence)
    target = normalize_text(target)

    if not target_concepts:
        return 0.0

    # Direct phrase matching
    if target and target in sentence:
        return 1.0

    matched = 0

    for concept in target_concepts:

        # Fallback concept: compare its words
        if concept == target:
            words = [
                word for word in target.split()
                if word not in {"and", "or", "the", "a", "an"}
            ]

            if words and all(word in sentence for word in words):
                matched += 1

        else:
            synonyms = CONCEPT_SYNONYMS.get(concept, [])

            if any(
                normalize_text(synonym) in sentence
                for synonym in synonyms
            ):
                matched += 1

    return matched / len(target_concepts)
# ============================================================
# 9. ENTITY MATCHING
# ============================================================

def entity_matches(entity_name, sentence):

    entity = normalize_text(entity_name)

    sentence = normalize_text(sentence)

    aliases = ENTITY_ALIASES.get(
        entity,
        [entity]
    )

    for alias in aliases:

        alias = normalize_text(alias)

        if alias and alias in sentence:

            return True

    return False


# ============================================================
# 10. RELATIONSHIP MATCHING
# ============================================================

def relationship_matches(relation, sentence):

    relation = normalize_text(relation)

    sentence = normalize_text(sentence)

    keywords = RELATIONSHIP_KEYWORDS.get(
        relation.upper(),
        [relation]
    )

    for keyword in keywords:

        if normalize_text(keyword) in sentence:

            return True

    return False


# ============================================================
# 11. TOPIC MATCHING
# ============================================================

def topic_matches(question, sentence):

    question_topics = detect_question_topics(question)

    sentence = normalize_text(sentence)

    if not question_topics:

        return True

    matches = 0

    total = len(question_topics)

    if "CUSTOMER_COMMUNICATION" in question_topics:

        if any(
            word in sentence
            for word in [
                "communication",
                "communications",
                "comms",
                "customer update",
                "customer updates",
                "outreach",
                "customer"
            ]
        ):

            matches += 1

    if "PRIVATE_ACCOUNT" in question_topics:

        if any(
            word in sentence
            for word in [
                "private",
                "dedicated",
                "enterprise"
            ]
        ):

            matches += 1

    if "RESPONSIBILITY" in question_topics:

        if any(
            word in sentence
            for word in [
                "owns",
                "responsible",
                "owner",
                "manages"
            ]
        ):

            matches += 1

    return matches / total


# ============================================================
# 12. DIRECT RELATIONSHIP DETECTION
# ============================================================

def detect_direct_relationship(
    question,
    source,
    target,
    relation,
    sentence
):
    sentence = str(sentence or "")
    normalized_sentence = normalize_text(sentence)
    normalized_source = normalize_text(source)

    
    # Match Support as a team, but avoid ordinary uses of "support".
    if normalized_source == "support":
        source_match = bool(
            re.search(r"\bsupport\b", normalized_sentence)
            and re.search(
                r"\b(owns|own|owner|responsible for|manages|handles)\b",
                normalized_sentence
            )
        )
    else:
        source_match = entity_matches(source, sentence)


    target_concept_score = calculate_target_concept_match(
        target, sentence
    )
    target_match = target_concept_score >= 0.50
    relationship_match = relationship_matches(relation, sentence)
    topic_score = topic_matches(question, sentence)

    communication_match = float(any(
        word in normalized_sentence
        for word in [
            "communication", "communications", "comms",
            "customer update", "customer updates", "outreach"
        ]
    ))

    private_match = float(any(
        word in normalized_sentence
        for word in ["private", "dedicated", "enterprise"]
    ))

    # Require the evidence sentence to express the relevant subject,
    # ownership predicate, and target together.
    if normalize_text(relation) == "reviews":
        ownership_context = relationship_match
    else:
        ownership_context = bool(
            re.search(
                r"\b(owns|own|responsible for|manages)\b",
                normalized_sentence
            )
        )
        
    target_relevant = target_match

    direct_relationship = bool(
        source_match
        and target_match
        and relationship_match
        and topic_score > 0
        and ownership_context
        and target_relevant
    )

    score = (
        0.25 * float(source_match)
        + 0.30 * target_concept_score
        + 0.20 * float(relationship_match)
        + 0.10 * topic_score
        + 0.10 * communication_match
        + 0.05 * private_match
    )

    if direct_relationship:
        score = min(score + 0.10, 1.0)

    return {
        "direct_relationship": direct_relationship,
        "direct_score": round(score, 4),
        "direct_sentence": sentence,
        "source_match": bool(source_match),
        "target_match": bool(target_match),
        "target_concept_score": round(target_concept_score, 4),
        "relationship_match": bool(relationship_match),
        "topic_match": round(topic_score, 4),
        "communication_match": communication_match,
        "private_match": private_match
    }


def calculate_evidence_score(
    semantic_score,
    source_match,
    target_concept_score,
    relationship_match,
    topic_match,
    question_score,
    direct_score,
    direct_relationship,
    question_relevance
):

    score = (

        0.10 * semantic_score

        + 0.10 * float(source_match)

        + 0.10 * target_concept_score

        + 0.10 * float(relationship_match)

        + 0.10 * topic_match

        + 0.10 * question_score

        + 0.20 * direct_score

        + 0.10 * float(direct_relationship)

        + 0.10 * max(
            question_relevance,
            0
        )
    )

    return round(
        min(score, 1.0),
        4
    )


# ============================================================
# 15. LOAD FAISS
# ============================================================

def load_faiss():

    print("\nLoading FAISS index...")

    index = faiss.read_index(
        FAISS_INDEX_FILE
    )

    mapping = pd.read_csv(
        FAISS_MAPPING_FILE
    )

    chunks = pd.read_parquet(
        CHUNKS_FILE
    )

    print(
        f"FAISS vectors : {index.ntotal}"
    )

    print(
        f"FAISS mapping : {len(mapping)}"
    )

    print(
        f"Chunks        : {len(chunks)}"
    )

    return index, mapping, chunks


# ============================================================
# 16. LOAD EMBEDDING MODEL
# ============================================================

def load_embedding_model():

    print("\nLoading embedding model...")

    model = SentenceTransformer(
        EMBEDDING_MODEL
    )

    print(
        f"Embedding model loaded: "
        f"{EMBEDDING_MODEL}"
    )

    return model


# ============================================================
# 17. VECTOR SEARCH
# ============================================================

def vector_search(
    question,
    index,
    mapping,
    chunks,
    model,
    top_k=VECTOR_TOP_K
):

    question_embedding = model.encode(
        [question],
        normalize_embeddings=True
    )

    question_embedding = np.asarray(
        question_embedding,
        dtype="float32"
    )

    scores, indices = index.search(
        question_embedding,
        top_k
    )

    results = []

    for rank, (
        score,
        faiss_index
    ) in enumerate(
        zip(scores[0], indices[0]),
        start=1
    ):

        if faiss_index < 0:
            continue

        row = mapping[
            mapping["faiss_index"]
            == faiss_index
        ]

        if row.empty:
            continue

        chunk_index = int(
            row.iloc[0]["chunk_dataframe_index"]
        )

        chunk = chunks.iloc[
            chunk_index
        ]

        results.append({

            "rank": rank,

            "score": float(score),

            "chunk_id":
                chunk.get(
                    "chunk_id",
                    ""
                ),

            "doc_id":
                chunk.get(
                    "doc_id",
                    ""
                ),

            "title":
                chunk.get(
                    "title",
                    ""
                ),

            "source_type":
                chunk.get(
                    "source_type",
                    ""
                ),

            "content":
                chunk.get(
                    "content",
                    ""
                )
        })

    return results


# ============================================================
# 18. NEO4J CONNECTION
# ============================================================

def create_neo4j_driver():

    driver = GraphDatabase.driver(
        NEO4J_URI,
        auth=(
            NEO4J_USER,
            NEO4J_PASSWORD
        )
    )

    driver.verify_connectivity()

    print(
        "Neo4j connection successful."
    )

    return driver


# ============================================================
# 19. GRAPH SEARCH
# ============================================================

def calculate_graph_question_relevance(question, graph_result):

    topics = detect_question_topics(question)

    question = normalize_text(question)
    target = normalize_text(graph_result.get("target", ""))
    source = normalize_text(graph_result.get("source", ""))
    relation = normalize_text(graph_result.get("relationship", ""))

    score = 0.0

    # Match meaningful question terms against source and target
    stop_words = {
        "who", "what", "where", "when", "why", "how",
        "is", "are", "the", "a", "an", "and", "or",
        "for", "to", "of", "in", "on", "with",
        "does", "do", "manages", "manage", "owns",
        "responsible", "responsibility"
    }

    question_words = {
        word for word in question.split()
        if word not in stop_words and len(word) > 2
    }

    graph_text = f"{source} {target}"

    if question_words:
        matched_words = sum(
            1 for word in question_words
            if word in graph_text
        )
        score += 0.70 * (matched_words / len(question_words))

    # Relationship relevance
    if "RESPONSIBILITY" in topics:
        if relation in ["owns", "responsible for", "manages"]:
            score += 0.20

    # Reviewer relationship relevance
    reviewer_terms = {
        "review", "reviews", "reviewer", "reviewers"
    }

    if (
        "CUSTOMER_COMMUNICATION" in topics
        and relation == "reviews"
        and any(term in question.split() for term in reviewer_terms)
    ):
        score += 0.20
    # Private account relevance
    if "PRIVATE_ACCOUNT" in topics:
        if any(term in target for term in [
            "private", "dedicated", "enterprise"
        ]):
            score += 0.10

    # Communication relevance
    if "CUSTOMER_COMMUNICATION" in topics:
        if any(term in target for term in [
            "communication", "communications",
            "updates", "customer", "outreach"
        ]):
            score += 0.10

    return round(score, 4)
# ============================================================
# 20. FIND RELEVANT EVIDENCE IN DOCUMENTS
# ============================================================

def find_document_evidence(
    graph_result,
    vector_results
):

    source = graph_result["source"]
    target = graph_result["target"]
    relation = graph_result["relationship"]

    evidence = []

    for vector in vector_results:

        content = vector["content"]

        relation_info = detect_direct_relationship(
            "",
            source,
            target,
            relation,
            content
        )

        source_match = relation_info[
            "source_match"
        ]

        target_score = relation_info[
            "target_concept_score"
        ]

        relationship_match = relation_info[
            "relationship_match"
        ]

        if (
            source_match
            or target_score > 0
            or relationship_match
        ):

            evidence.append({

                "content":
                    content,

                "title":
                    vector["title"],

                "semantic_score":
                    vector["score"],

                **relation_info
            })

    return evidence


# ============================================================
# 21. LINK GRAPH RELATIONSHIPS TO DOCUMENT EVIDENCE
# ============================================================

def link_graph_to_documents(
    question,
    graph_results,
    vector_results,
    chunks
):
    linked_results = []

    for graph in graph_results:
        evidence_candidates = []

        # Retrieve the exact source chunk linked to this graph relationship.
        relationship_properties = (
            graph.get("relationship_properties", {}) or {}
        )

        source_chunk_id = str(
            relationship_properties.get("source_chunk_id", "") or ""
        ).strip()

        source_doc_id = str(
            relationship_properties.get("source_doc_id", "") or ""
        ).strip()

        candidate_vectors = [] if source_chunk_id else list(vector_results)

        if source_chunk_id:
            exact_rows = chunks[
                chunks["chunk_id"].astype(str).str.strip()
                == source_chunk_id
            ]

            if source_doc_id:
                exact_rows = exact_rows[
                    exact_rows["doc_id"].astype(str).str.strip()
                    == source_doc_id
                ]

            if not exact_rows.empty:
                row = exact_rows.iloc[0]

                already_present = any(
                    str(v.get("chunk_id", "")).strip()
                    == source_chunk_id
                    for v in candidate_vectors
                )

                if not already_present:
                    candidate_vectors.append({
                        "score": 0.0,
                        "chunk_id": source_chunk_id,
                        "doc_id": str(row["doc_id"]),
                        "title": str(row["title"]),
                        "content": str(row["content"]),
                    })

        for vector in candidate_vectors:
            content = str(vector.get("content", "") or "")

            # Check short evidence spans individually.
            evidence_spans = [
                span.strip()
                for span in re.split(
                    r"(?<=[.!?])\s+|[\r\n]+",
                    content
                )
                if span.strip()
            ]

            valid_spans = []

            for span in evidence_spans:
                relation_info = detect_direct_relationship(
                    question,
                    graph["source"],
                    graph["target"],
                    graph["relationship"],
                    span
                )

                source_name = normalize_text(graph["source"])
                
                explicit_ownership = True

                # Special validation for Support ownership.
                if source_name == "support":
                    explicit_ownership = bool(
                        re.search(
                            r"\b(support owns|support team owns|support is responsible for|"
                            r"owned by support|handled by support)\b",
                            normalize_text(span)
                        )
                    )

                if (
                    relation_info["direct_relationship"]
                    and relation_info["source_match"]
                    and relation_info["target_match"]
                    and relation_info["relationship_match"]
                    and explicit_ownership
                ):
   
                    valid_spans.append(relation_info)

            if valid_spans:
                relation_info = max(
                    valid_spans,
                    key=lambda item: item["direct_score"]
                )
                evidence_content = relation_info["direct_sentence"]

            else:
                # Keep diagnostic information but do not verify
                # a claim using unrelated terms across the whole chunk.
                relation_info = detect_direct_relationship(
                    question,
                    graph["source"],
                    graph["target"],
                    graph["relationship"],
                    ""
                )
                relation_info["direct_relationship"] = False
                evidence_content = content

            question_relevance = calculate_graph_question_relevance(
                question,
                graph
            )

            evidence_score = calculate_evidence_score(
                vector["score"],
                relation_info["source_match"],
                relation_info["target_concept_score"],
                relation_info["relationship_match"],
                relation_info["topic_match"],
                question_relevance,
                relation_info["direct_score"],
                relation_info["direct_relationship"],
                question_relevance
            )

            evidence_candidates.append({
                "title": vector.get("title", ""),
                "content": evidence_content,
                "chunk_id": vector.get("chunk_id", ""),
                "doc_id": vector.get("doc_id", ""),
                "semantic_score": vector["score"],
                "evidence_score": evidence_score,
                "question_relevance": question_relevance,
                **relation_info
            })

        evidence_candidates.sort(
            key=lambda item: item["evidence_score"],
            reverse=True
        )

        linked_results.append({
            "graph": graph,
            "evidence": evidence_candidates[:3]
        })

    return linked_results


def is_private_account_relationship(
    graph
):

    target = normalize_text(
        graph.get("target", "")
    )

    return any(
        term in target
        for term in [
            "private",
            "dedicated",
            "enterprise"
        ]
    )


# ============================================================
# 23. VERIFIED RELATIONSHIPS
# ============================================================

def get_verified_relationships(
    question,
    linked_results
):

    topics = detect_question_topics(
        question
    )

    verified = []

    for item in linked_results:

        graph = item["graph"]

        # Reject relationships that are not sufficiently relevant
        # to the user's question.
        if graph.get("question_relevance", 0) < 0.50:
            continue

        evidence_list = item["evidence"]

        # ----------------------------------------------------
        # IMPORTANT V6.2 FILTER
        # ----------------------------------------------------

        if (
            "PRIVATE_ACCOUNT" in topics
            and not is_private_account_relationship(
                graph
            )
        ):

            continue

        best_evidence = None

        for evidence in evidence_list:
            if (
                evidence[
                    "direct_relationship"
                ]
                and evidence[
                    "source_match"
                ]
                and evidence[
                    "target_match"
                ]
                and evidence[
                    "relationship_match"
                ]
                and evidence.get("topic_match", 0) > 0
            ):

                best_evidence = evidence

                break

        if best_evidence is None:

            continue

        verified.append({

            "source":
                graph["source"],

            "relationship":
                graph["relationship"],

            "target":
                graph["target"],

            "graph_score":
                graph["score"],

            "question_relevance":
                graph[
                    "question_relevance"
                ],

            "evidence_score":
                best_evidence[
                    "evidence_score"
                ],

            "direct_score":
                best_evidence[
                    "direct_score"
                ],

            "evidence":
                best_evidence[
                    "content"
                ],

            "title":
                best_evidence["title"],

            "source_doc_id":
                best_evidence.get("doc_id", ""),

            "source_chunk_id":
                best_evidence.get("chunk_id", "")
        })

    # --------------------------------------------------------
    # FINAL RANKING
    # --------------------------------------------------------

    verified.sort(
        key=lambda x: (
            int(
                any(
                    term in normalize_text(question)
                    for term in ["hosted", "self serve", "self-serve"]
                )
                and any(
                    term in normalize_text(x["target"])
                    for term in ["hosted", "self serve", "self-serve"]
                )
            ),
            x["question_relevance"],
            x["direct_score"],
            x["evidence_score"],
            x["graph_score"]
        ),
        reverse=True
    )

    return verified[:FINAL_TOP_K]

# ============================================================
# 24. BUILD RAG CONTEXT
# ============================================================

def build_rag_context(
    question,
    vector_results,
    verified_results
):

    context = []

    context.append(
        "QUESTION:\n"
        + question
    )

    context.append(
        "\nVERIFIED GRAPH RELATIONSHIPS:"
    )

    for i, result in enumerate(
        verified_results or [],
        start=1
    ):
        
        context.append(

            f"\n{i}. "
            f"{result['source']} "
            f"--{result['relationship']}--> "
            f"{result['target']}\n"

            f"Evidence: "
            f"{result['evidence']}\n"

            f"Source document: "
            f"{result['title']}"
        )

    context.append(
        "\nVECTOR EVIDENCE:"
    )

    for i, result in enumerate(
        vector_results[:5],
        start=1
    ):

        context.append(

            f"\n{i}. "
            f"{result['title']}\n"
            f"{result['content']}"
        )

    return "\n".join(
        context
    )


# ============================================================
# 25. PRINT VERIFIED ANSWER
# ============================================================

def print_verified_answer(
    question,
    verified_results
):

    print(
        "\n"
        + "=" * 70
    )

    print(
        "FINAL VERIFIED ANSWER"
    )

    print(
        "=" * 70
    )

    if not verified_results:

        print(
            "\nNo verified relationship found."
        )

        return

    print(
        f"\nQuestion: {question}\n"
    )

    for i, result in enumerate(
        verified_results,
        start=1
    ):

        print(
            f"{i}. "
            f"{result['source']} "
            f"--{result['relationship']}--> "
            f"{result['target']}"
        )

        print(
            f"   Evidence Score: "
            f"{result['evidence_score']}"
        )

        print(
            f"   Question Relevance: "
            f"{result['question_relevance']}"
        )

        print(
            f"   Direct Score: "
            f"{result['direct_score']}"
        )

        print(
            f"   Evidence: "
            f"{result['evidence']}"
        )

        print(
            f"   Source: "
            f"{result['title']}"
        )

        print()

# ============================================================
# GRAPH SEARCH
# ============================================================

def graph_search(driver, question, top_k=GRAPH_TOP_K):

    question_topics = detect_question_topics(question)

    concepts = []

    if "CUSTOMER_COMMUNICATION" in question_topics:
        concepts.extend([
            "communication", "communications",
            "updates", "customer"
        ])

    if "PRIVATE_ACCOUNT" in question_topics:
        concepts.extend([
            "private", "dedicated", "enterprise"
        ])

    if "RESPONSIBILITY" in question_topics:
        concepts.extend([
            "owns", "responsible", "manages"
        ])

    concepts = list(set(concepts))

    query = """
    MATCH (s)-[r]->(t)
    RETURN
        coalesce(s.name, "Unknown") AS source,
        type(r) AS relationship,
        coalesce(t.name, "Unknown") AS target,
        properties(r) AS relationship_properties
    """

    results = []

    with driver.session(database=NEO4J_DATABASE) as session:

        records = session.run(query)

        for record in records:

            source = record["source"]
            relation = record["relationship"]
            target = record["target"]

            relationship_properties = dict(
                record["relationship_properties"] or {}
            )

            text = normalize_text(
                f"{source} {relation} {target}"
            )

            score = sum(
                1 for concept in concepts
                if concept in text
            )

            question_relevance = (
                calculate_graph_question_relevance(
                    question,
                    {
                        "source": source,
                        "relationship": relation,
                        "target": target
                    }
                )
            )

            final_score = score + question_relevance * 10

            results.append({
                "source": source,
                "relationship": relation,
                "target": target,
                "relationship_properties": relationship_properties,
                "score": round(final_score, 4),
                "question_relevance": question_relevance
            })

    results.sort(
        key=lambda x: x["score"],
        reverse=True
    )

    return results[:top_k]

# ============================================================
# 26. MAIN HYBRID SEARCH
# ============================================================

def hybrid_search(
    question
):

    print(
        "\n"
        + "=" * 70
    )

    print(
        "MEMORA HYBRID RETRIEVAL V6.2"
    )

    print(
        "Evidence Verification + Graph + Vector + RAG"
    )

    print(
        "Question-Aware Relationship Ranking"
    )

    print(
        "=" * 70
    )

    topics = detect_question_topics(
        question
    )

    print(
        f"\nDetected topics: "
        f"{', '.join(sorted(topics))}"
    )

    print(
        f"\nQuestion: {question}"
    )

    # --------------------------------------------------------
    # Load FAISS
    # --------------------------------------------------------

    index, mapping, chunks = (
        load_faiss()
    )

    # --------------------------------------------------------
    # Load model
    # --------------------------------------------------------

    model = (
        load_embedding_model()
    )

    # --------------------------------------------------------
    # Vector search
    # --------------------------------------------------------

    print(
        "\n"
        + "-" * 70
    )

    print(
        "VECTOR SEARCH"
    )

    print(
        "-" * 70
    )

    vector_results = vector_search(
        question,
        index,
        mapping,
        chunks,
        model
    )

    for result in vector_results[:5]:

        print(
            f"\n{result['rank']}. "
            f"{result['title']}"
        )

        print(
            f"   Score: "
            f"{result['score']:.4f}"
        )

    # --------------------------------------------------------
    # Neo4j
    # --------------------------------------------------------

    print(
        "\n"
        + "-" * 70
    )

    print(
        "GRAPH SEARCH"
    )

    print(
        "-" * 70
    )

    driver = None

    try:

        driver = create_neo4j_driver()

        graph_results = graph_search(
            driver,
            question
        )

    finally:

        if driver:

            driver.close()

    for i, result in enumerate(
        graph_results,
        start=1
    ):

        print(
            f"\n{i}. "
            f"{result['source']} "
            f"--{result['relationship']}--> "
            f"{result['target']}"
        )

        print(
            f"   Score: "
            f"{result['score']}"
        )

        print(
            f"   Question relevance: "
            f"{result['question_relevance']}"
        )

    # --------------------------------------------------------
    # Evidence linking
    # --------------------------------------------------------

    print(
        "\n"
        + "-" * 70
    )

    print(
        "EVIDENCE VERIFICATION"
    )

    print(
        "-" * 70
    )

    linked_results = (
        link_graph_to_documents(
            question,
            graph_results,
            vector_results,
            chunks
        )
    )

    # --------------------------------------------------------
    # Verified relationships
    # --------------------------------------------------------

    verified_results = (
        get_verified_relationships(
            question,
            linked_results
        )
    )

    # --------------------------------------------------------
    # Print answer
    # --------------------------------------------------------

    print_verified_answer(
        question,
        verified_results
    )

    # --------------------------------------------------------
    # RAG context
    # --------------------------------------------------------

    print(
        "\n"
        + "=" * 70
    )

    print(
        "RAG CONTEXT PREVIEW"
    )

    print(
        "=" * 70
    )

    rag_context = (
        build_rag_context(
            question,
            vector_results,
            verified_results
        )
    )

    print(
        rag_context[:8000]
    )

    return {

        "question":
            question,

        "topics":
            topics,

        "vector_results":
            vector_results,

        "graph_results":
            graph_results,

        "verified_results":
            verified_results,

        "rag_context":
            rag_context
    }


# ============================================================
# 27. RUN TEST
# ============================================================

if __name__ == "__main__":

    TEST_QUESTION = (
        "Who reviews customer communications for model rollouts?"
    )

    hybrid_search(
        TEST_QUESTION
    )