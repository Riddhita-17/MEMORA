import os
import pandas as pd
import re
from neo4j import GraphDatabase

# ============================================================
# NEO4J CONNECTION
# ============================================================

NEO4J_URI = "neo4j://127.0.0.1:7687"
NEO4J_USERNAME = "neo4j"

# ============================================================
# IMPORTANT:
# Replace ONLY the text below with the password
# you created for your Neo4j database.
# Do NOT share your password with me.
# ============================================================

NEO4J_PASSWORD = os.environ.get("NEO4J_PASSWORD", "")

NEO4J_DATABASE = "neo4j"

if not NEO4J_PASSWORD:
    raise RuntimeError(
        "NEO4J_PASSWORD environment variable is not set. "
        "Set it before running the importer."
    )


# ============================================================
# MEMORA DATA FILES
# ============================================================

ENTITY_FILE = "data/MEMORA_graph_entities.csv"
RELATIONSHIP_FILE = "data/MEMORA_graph_relationships.csv"


# ============================================================
# VALID RELATIONSHIP TYPES
# ============================================================

VALID_RELATIONSHIPS = {
    "OWNS",
    "RESPONSIBLE_FOR",
    "MANAGES",
    "WORKS_ON",
    "WORKS_IN",
    "USES",
    "ATTENDED",
    "MADE_DECISION",
    "DOCUMENTED_IN",
    "PART_OF",
    "RELATED_TO",
    "REVIEWS"
}


# ============================================================
# LOAD MEMORA DATA
# ============================================================

print("=" * 70)
print("MEMORA → NEO4J IMPORT")
print("=" * 70)

print("\nLoading entities...")
entities = pd.read_csv(ENTITY_FILE)

print("Loading relationships...")
relationships = pd.read_csv(RELATIONSHIP_FILE)

print(f"\nEntities loaded: {len(entities)}")
print(f"Relationships loaded: {len(relationships)}")


# ============================================================
# CONNECT TO NEO4J
# ============================================================

print("\nConnecting to Neo4j...")

driver = GraphDatabase.driver(
    NEO4J_URI,
    auth=(NEO4J_USERNAME, NEO4J_PASSWORD)
)

try:

    driver.verify_connectivity()

    print("Neo4j connection successful!")


    # ========================================================
    # CREATE CONSTRAINTS
    # ========================================================

    print("\nCreating constraints...")

    with driver.session(database=NEO4J_DATABASE) as session:

        session.run("""
            CREATE CONSTRAINT memora_entity_id IF NOT EXISTS
            FOR (e:Entity)
            REQUIRE e.entity_id IS UNIQUE
        """)

        session.run("""
            CREATE CONSTRAINT memora_concept_name IF NOT EXISTS
            FOR (c:Concept)
            REQUIRE c.name IS UNIQUE
        """)

    print("Constraints ready.")


    # ========================================================
    # IMPORT ENTITIES
    # ========================================================

    print("\n" + "=" * 70)
    print("IMPORTING ENTITIES")
    print("=" * 70)

    entity_query = """
    MERGE (e:Entity {entity_id: $entity_id})

    SET e.surface_form = $surface_form,
        e.name = $canonical_name,
        e.canonical_name = $canonical_name,
        e.entity_type = $entity_type,
        e.confidence = $confidence,
        e.composite_entity = $composite_entity,
        e.validation_status = $validation_status,
        e.normalization_method = $normalization_method,
        e.source_document = $source_document,
        e.source_doc_id = $source_doc_id
    """

    entity_count = 0

    with driver.session(database=NEO4J_DATABASE) as session:

        for _, row in entities.iterrows():

            validation_status = str(
                row.get("validation_status", "")
            ).strip().upper()

            if validation_status != "ACCEPT":
                print(
                    f"Skipping entity with status "
                    f"{validation_status or 'MISSING'}: "
                    f"{row.get('entity_id', '')} - "
                    f"{row.get('canonical_name', '')}"
                )
                continue

            entity_id = str(row["entity_id"])

            session.run(
                entity_query,
                entity_id=entity_id,
                surface_form=str(row["surface_form"]),
                canonical_name=str(row["canonical_name"]),
                entity_type=str(row["entity_type"]),
                confidence=str(row["confidence"]),
                composite_entity=bool(row["composite_entity"]),
                validation_status=str(
                    row["validation_status"]
                ),
                normalization_method=str(
                    row["normalization_method"]
                ),
                source_document=str(
                    row.get("source_document", "")
                ),
                source_doc_id=str(
                    row.get("source_doc_id", "")
                )
            )

            entity_count += 1

    print(f"Entities imported: {entity_count}")


    # ========================================================
    # IMPORT RELATIONSHIPS
    # ========================================================

    print("\n" + "=" * 70)
    print("IMPORTING RELATIONSHIPS")
    print("=" * 70)

    relationship_count = 0
    unresolved_count = 0

    with driver.session(database=NEO4J_DATABASE) as session:

        for _, row in relationships.iterrows():

            validation_status = str(
                row.get("validation_status", "")
            ).strip().upper()

            if validation_status != "ACCEPT":
                print(
                    f"Skipping relationship with status "
                    f"{validation_status or 'MISSING'}: "
                    f"{row.get('source_entity', '')} -> "
                    f"{row.get('target_entity', '')}"
                )
                continue

            relationship_type = str(
                row["relationship"]
            ).strip()

            # ------------------------------------------------
            # Safety check
            # ------------------------------------------------

            if relationship_type not in VALID_RELATIONSHIPS:

                print(
                    f"Skipping invalid relationship: "
                    f"{relationship_type}"
                )

                continue


            source_id = row["source_entity_id"]

            source_name = str(
                row["source_entity"]
            ).strip()

            target_id = row["target_entity_id"]

            target_name = str(
                row["target_entity"]
            ).strip()

            target_type = str(
                row["target_type"]
            ).strip()

            source_status = str(
                row["source_status"]
            ).strip()


            # ------------------------------------------------
            # HANDLE RESOLVED ENTITY SOURCE
            # ------------------------------------------------

            if (
                pd.notna(source_id)
                and str(source_id).strip() != ""
                and str(source_id).lower() != "nan"
            ):

                source_id = str(source_id).strip()

                # Dynamic relationship type is safe here because
                # it comes only from our whitelist above.

                query = f"""
                MATCH (source:Entity {{entity_id: $source_id}})

                MERGE (target:Concept {{name: $target_name}})

                SET target.target_type = $target_type

                MERGE (source)-[r:{relationship_type}]->(target)

                SET r.validation_status = $validation_status,
                    r.validation_reason = $validation_reason,
                    r.source_status = $source_status,
                    r.original_source = $original_source,
                    r.original_target = $original_target,
                    r.source_document = $source_document,
                    r.source_doc_id = $source_doc_id,
                    r.source_chunk_id = $source_chunk_id,
                    r.evidence = $evidence,
                    r.confidence = $confidence,
                    r.extraction_method = $extraction_method
                """

                session.run(
                    query,
                    source_id=source_id,
                    target_name=target_name,
                    target_type=target_type,
                    validation_status=str(
                        row["validation_status"]
                    ),
                    validation_reason=str(
                        row["validation_reason"]
                    ),
                    source_status=source_status,
                    original_source=source_name,
                    original_target=target_name,
                    source_document=str(
                        row.get("source_document", "")
                    ),
                    source_doc_id=str(
                        row.get("source_doc_id", "")
                    ),

                    source_chunk_id=str(
                        row.get("source_chunk_id", "")
                    ),
                    evidence=str(
                        row.get("evidence", "")
                    ),
                    confidence=str(
                        row.get("confidence", "")
                    ),
                    extraction_method=str(
                        row.get("extraction_method", "")
                    )
                )

            # ------------------------------------------------
            # HANDLE UNRESOLVED SOURCE
            # ------------------------------------------------

            else:

                unresolved_count += 1

                query = f"""
                MERGE (source:Entity:UnresolvedSource
                       {{name: $source_name}})

                SET source.entity_type = "UNKNOWN",
                    source.status = "UNRESOLVED"

                MERGE (target:Concept {{name: $target_name}})

                SET target.target_type = $target_type

                MERGE (source)-[r:{relationship_type}]->(target)

                SET r.validation_status = $validation_status,
                    r.validation_reason = $validation_reason,
                    r.source_status = "UNRESOLVED",
                    r.original_source = $original_source,
                    r.original_target = $original_target,
                    r.source_document = $source_document,
                    r.source_doc_id = $source_doc_id,
                    r.source_chunk_id = $source_chunk_id,
                    r.evidence = $evidence,
                    r.confidence = $confidence,
                    r.extraction_method = $extraction_method
                """

                session.run(
                    query,
                    source_name=source_name,
                    target_name=target_name,
                    target_type=target_type,
                    validation_status=str(
                        row["validation_status"]
                    ),
                    validation_reason=str(
                        row["validation_reason"]
                    ),
                    original_source=source_name,
                    original_target=target_name,
                    source_document=str(
                        row.get("source_document", "")
                    ),
                    source_doc_id=str(
                        row.get("source_doc_id", "")
                    ),
                    source_chunk_id=str(
                        row.get("source_chunk_id", "")
                    ),
                    evidence=str(
                        row.get("evidence", "")
                    ),
                    confidence=str(
                        row.get("confidence", "")
                    ),
                    extraction_method=str(
                        row.get("extraction_method", "")
                    )
                )

            relationship_count += 1

            print(
                f"{relationship_count:02d}. "
                f"{source_name} "
                f"--[{relationship_type}]--> "
                f"{target_name}"
            )


    # ========================================================
    # IMPORT SUMMARY
    # ========================================================

    print("\n" + "=" * 70)
    print("IMPORT COMPLETE")
    print("=" * 70)

    print(f"\nEntities imported: {entity_count}")
    print(f"Relationships imported: {relationship_count}")
    print(f"Unresolved sources: {unresolved_count}")


    # ========================================================
    # VERIFY GRAPH
    # ========================================================

    print("\n" + "=" * 70)
    print("VERIFYING NEO4J GRAPH")
    print("=" * 70)

    with driver.session(database=NEO4J_DATABASE) as session:

        result = session.run("""
            MATCH (n)
            RETURN count(n) AS node_count
        """)

        node_count = result.single()["node_count"]


        result = session.run("""
            MATCH ()-[r]->()
            RETURN count(r) AS relationship_count
        """)

        relationship_count_db = (
            result.single()["relationship_count"]
        )


    print(f"\nNodes in Neo4j: {node_count}")
    print(
        f"Relationships in Neo4j: "
        f"{relationship_count_db}"
    )

    print("\nMEMORA Knowledge Graph import successful! 🔥")


finally:

    driver.close()

    print("\nNeo4j connection closed.")