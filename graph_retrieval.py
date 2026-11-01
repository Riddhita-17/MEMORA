from neo4j import GraphDatabase
import re
import os


# ============================================================
# NEO4J CONFIGURATION
# ============================================================

NEO4J_URI = "neo4j://127.0.0.1:7687"
NEO4J_USERNAME = "neo4j"
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "")


# ============================================================
# GRAPH RETRIEVER V5
# ============================================================

class GraphRetriever:

    def __init__(self, uri, username, password):

        self.driver = GraphDatabase.driver(
            uri,
            auth=(username, password)
        )

    def close(self):
        self.driver.close()

    # ========================================================
    # TOKENIZATION
    # ========================================================

    def tokenize(self, text):

        text = text.lower()

        tokens = re.findall(
            r"\b[a-zA-Z]+\b",
            text
        )

        stop_words = {
            "who", "what", "which", "where",
            "when", "why", "how",
            "is", "are", "was", "were",
            "the", "a", "an",
            "for", "to", "of",
            "and", "in", "on",
            "with",
            "does", "do",
            "can", "could", "should"
        }

        return [
            token
            for token in tokens
            if token not in stop_words
        ]

    # ========================================================
    # INTENT DETECTION
    # ========================================================

    def detect_intent(self, question):

        q = question.lower()

        if any(word in q for word in [
            "responsible",
            "owns",
            "owner",
            "handled",
            "handle",
            "in charge",
            "who manages"
        ]):
            return "RESPONSIBILITY"

        if any(word in q for word in [
            "works on",
            "working on",
            "worked on",
            "contributed"
        ]):
            return "WORK"

        if any(word in q for word in [
            "manage",
            "managed",
            "management"
        ]):
            return "MANAGEMENT"

        return "GENERAL"

    # ========================================================
    # TOPIC + CONSTRAINT DETECTION
    # ========================================================

    def detect_topics(self, question):

        q = question.lower()

        topics = []

        # Customer communication topic
        if any(word in q for word in [
            "customer",
            "communication",
            "updates",
            "looped"
        ]):
            topics.append("CUSTOMER_COMMUNICATION")

        # Private account constraint
        if any(word in q for word in [
            "private",
            "dedicated",
            "enterprise"
        ]):
            topics.append("PRIVATE_ACCOUNT")

        # Incident topic
        if any(word in q for word in [
            "incident",
            "rollback",
            "status",
            "outage",
            "mitigation"
        ]):
            topics.append("INCIDENT")

        # Routing topic
        if any(word in q for word in [
            "route",
            "routing",
            "gateway",
            "router"
        ]):
            topics.append("ROUTING")

        # Security topic
        if any(word in q for word in [
            "kms",
            "key",
            "iam",
            "security",
            "access"
        ]):
            topics.append("SECURITY")

        return topics

    # ========================================================
    # FETCH GRAPH FACTS
    # ========================================================

    def fetch_graph_facts(self):

        query = """
        MATCH (source)-[r]->(target)

        RETURN
            source.name AS source_name,
            labels(source) AS source_labels,
            type(r) AS relationship,
            target.name AS target_name,
            labels(target) AS target_labels
        """

        with self.driver.session() as session:

            result = session.run(query)

            facts = []

            for record in result:

                source_labels = record["source_labels"]
                target_labels = record["target_labels"]

                source_type = (
                    source_labels[0]
                    if source_labels
                    else "UNKNOWN"
                )

                target_type = (
                    target_labels[0]
                    if target_labels
                    else "UNKNOWN"
                )

                facts.append({
                    "source": record["source_name"],
                    "source_type": source_type,
                    "relationship": record["relationship"],
                    "target": record["target_name"],
                    "target_type": target_type
                })

            return facts

    # ========================================================
    # TOPIC KEYWORDS
    # ========================================================

    def get_topic_keywords(self, topics):

        keywords = set()

        if "CUSTOMER_COMMUNICATION" in topics:

            keywords.update([
                "customer",
                "communication",
                "communications",
                "update",
                "updates",
                "looped",
                "account",
                "support"
            ])

        if "PRIVATE_ACCOUNT" in topics:

            keywords.update([
                "private",
                "dedicated",
                "enterprise"
            ])

        if "INCIDENT" in topics:

            keywords.update([
                "incident",
                "rollback",
                "status",
                "mitigation",
                "comms",
                "message"
            ])

        if "ROUTING" in topics:

            keywords.update([
                "routing",
                "route",
                "gateway",
                "router",
                "destination"
            ])

        if "SECURITY" in topics:

            keywords.update([
                "kms",
                "key",
                "iam",
                "access",
                "security",
                "policy"
            ])

        return keywords

    # ========================================================
    # SCORE FACT
    # ========================================================

    def score_fact(
        self,
        fact,
        tokens,
        intent,
        topics
    ):

        score = 0

        source = fact["source"].lower()
        relationship = fact["relationship"].lower()
        target = fact["target"].lower()

        combined = (
            source + " " +
            relationship + " " +
            target
        )

        topic_keywords = self.get_topic_keywords(topics)

        # ----------------------------------------------------
        # QUERY TERM MATCHING
        # ----------------------------------------------------

        for token in tokens:

            if token in source:
                score += 6

            if token in target:
                score += 8

            if token in relationship:
                score += 4

        # ----------------------------------------------------
        # TOPIC MATCHING
        # ----------------------------------------------------

        topic_matches = 0

        for keyword in topic_keywords:

            if keyword in combined:

                score += 5
                topic_matches += 1

        # ----------------------------------------------------
        # INTENT
        # ----------------------------------------------------

        if intent == "RESPONSIBILITY":

            if fact["relationship"] == "OWNS":
                score += 12

            elif fact["relationship"] == "RESPONSIBLE_FOR":
                score += 5

            elif fact["relationship"] == "MANAGES":
                score += 4

        elif intent == "WORK":

            if fact["relationship"] == "WORKS_ON":
                score += 12

        elif intent == "MANAGEMENT":

            if fact["relationship"] == "MANAGES":
                score += 12

        # ----------------------------------------------------
        # CUSTOMER COMMUNICATION
        # ----------------------------------------------------

        if "CUSTOMER_COMMUNICATION" in topics:

            communication_terms = [
                "customer",
                "communication",
                "communications",
                "update",
                "updates",
                "looped",
                "account"
            ]

            if any(
                term in combined
                for term in communication_terms
            ):
                score += 8

            unrelated_terms = [
                "kms",
                "keyref",
                "iam",
                "gpu",
                "ingress",
                "kernel",
                "probe",
                "shard",
                "capacity"
            ]

            if any(
                term in combined
                for term in unrelated_terms
            ):
                score -= 15

        # ----------------------------------------------------
        # PRIVATE ACCOUNT BOOST
        # ----------------------------------------------------

        if "PRIVATE_ACCOUNT" in topics:

            private_terms = [
                "private",
                "dedicated",
                "enterprise"
            ]

            if any(
                term in combined
                for term in private_terms
            ):
                score += 20

            else:
                score -= 15

        # ----------------------------------------------------
        # TOPIC RELEVANCE
        # ----------------------------------------------------

        if topics and topic_matches == 0:

            score -= 15

        return score

    # ========================================================
    # RETRIEVE
    # ========================================================

    def retrieve(self, question, top_k=10):

        tokens = self.tokenize(question)

        intent = self.detect_intent(question)

        topics = self.detect_topics(question)

        facts = self.fetch_graph_facts()

        scored_results = []

        for fact in facts:

            score = self.score_fact(
                fact,
                tokens,
                intent,
                topics
            )

            if score > 0:

                result = fact.copy()

                result["score"] = score

                scored_results.append(result)

        scored_results.sort(
            key=lambda x: x["score"],
            reverse=True
        )

        return {
            "intent": intent,
            "topics": topics,
            "tokens": tokens,
            "results": scored_results[:top_k]
        }

    # ========================================================
    # MULTI-HOP GRAPH REASONING
    # ========================================================

    def multi_hop_reasoning(
        self,
        question,
        retrieval
    ):

        results = retrieval["results"]
        topics = retrieval["topics"]

        if not results:

            return (
                "No relevant organizational knowledge "
                "was found."
            )

        # ----------------------------------------------------
        # CUSTOMER COMMUNICATION
        # ----------------------------------------------------

        if "CUSTOMER_COMMUNICATION" in topics:

            private_account = (
                "PRIVATE_ACCOUNT" in topics
            )

            relevant_facts = []

            for result in results:

                combined = (
                    result["source"].lower()
                    + " "
                    + result["target"].lower()
                )

                # Correct relationship
                if result["relationship"] not in [
                    "OWNS",
                    "RESPONSIBLE_FOR",
                    "MANAGES"
                ]:
                    continue

                # Must actually concern communication
                communication_match = any(
                    term in combined
                    for term in [
                        "customer",
                        "communication",
                        "communications",
                        "update",
                        "updates",
                        "looped"
                    ]
                )

                if not communication_match:
                    continue

                # ------------------------------------------------
                # PRIVATE ACCOUNT FILTER
                # ------------------------------------------------

                if private_account:

                    private_match = any(
                        term in combined
                        for term in [
                            "private",
                            "dedicated",
                            "enterprise"
                        ]
                    )

                    if not private_match:
                        continue

                # Strong result only
                if result["score"] >= 30:

                    relevant_facts.append(result)

            # ------------------------------------------------
            # REMOVE DUPLICATES
            # ------------------------------------------------

            unique_facts = []

            seen = set()

            for fact in relevant_facts:

                key = (
                    fact["source"],
                    fact["relationship"],
                    fact["target"]
                )

                if key not in seen:

                    seen.add(key)

                    unique_facts.append(fact)

            # ------------------------------------------------
            # BUILD ANSWER
            # ------------------------------------------------

            if unique_facts:

                answer_lines = []

                for fact in unique_facts[:5]:

                    answer_lines.append(
                        f'{fact["source"]} '
                        f'{fact["relationship"].lower()} '
                        f'{fact["target"]}'
                    )

                return (
                    "Based on the MEMORA Knowledge Graph:\n\n"
                    + "\n".join(
                        f"• {line}"
                        for line in answer_lines
                    )
                )

        # ----------------------------------------------------
        # GENERAL REASONING
        # ----------------------------------------------------

        answer_lines = []

        for result in results[:5]:

            answer_lines.append(
                f'{result["source"]} '
                f'{result["relationship"].lower()} '
                f'{result["target"]}'
            )

        return (
            "Based on the MEMORA Knowledge Graph:\n\n"
            + "\n".join(
                f"• {line}"
                for line in answer_lines
            )
        )


# ============================================================
# DISPLAY RESULTS
# ============================================================

def display_results(question, retrieval):

    print("\n" + "=" * 70)
    print("MEMORA GRAPH RETRIEVAL V5")
    print("=" * 70)

    print("\nQuestion:")
    print(question)

    print("\nDetected intent:")
    print(retrieval["intent"])

    print("\nDetected topics:")
    print(retrieval["topics"])

    print("\nQuery tokens:")
    print(retrieval["tokens"])

    print("\nResults found:")
    print(len(retrieval["results"]))

    print()

    for index, result in enumerate(
        retrieval["results"],
        start=1
    ):

        print(
            f"{index:02d}. "
            f'{result["source"]} '
            f'--[{result["relationship"]}]--> '
            f'{result["target"]}'
        )

        print(
            f'    Score: {result["score"]}'
        )

        print(
            f'    Source type: '
            f'{result["source_type"]}'
        )

        print(
            f'    Target type: '
            f'{result["target_type"]}'
        )

        print()


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":

    question = (
        "Who is responsible for customer communication "
        "for private accounts?"
    )

    retriever = GraphRetriever(
        NEO4J_URI,
        NEO4J_USERNAME,
        NEO4J_PASSWORD
    )

    try:

        print(
            "Connected to MEMORA Knowledge Graph."
        )

        retrieval = retriever.retrieve(
            question,
            top_k=10
        )

        display_results(
            question,
            retrieval
        )

        print("=" * 70)
        print("MEMORA MULTI-HOP GRAPH REASONING")
        print("=" * 70)

        answer = retriever.multi_hop_reasoning(
            question,
            retrieval
        )

        print("\nReasoned Answer:\n")
        print(answer)

    except Exception as e:

        print("\nERROR:")
        print(type(e).__name__)
        print(e)

    finally:

        retriever.close()

        print(
            "\nNeo4j connection closed."
        )