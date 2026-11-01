import pandas as pd

# ============================================================
# FILE PATHS
# ============================================================

ENTITY_FILE = "data/MEMORA_entities_validated.csv"
RELATIONSHIP_FILE = "data/MEMORA_relationships_validated.csv"

OUTPUT_ENTITIES = "data/MEMORA_graph_entities.csv"
OUTPUT_RELATIONSHIPS = "data/MEMORA_graph_relationships.csv"


# ============================================================
# LOAD DATA
# ============================================================

print("Loading validated entities...")
entities = pd.read_csv(ENTITY_FILE)

print("Loading validated relationships...")
relationships = pd.read_csv(RELATIONSHIP_FILE)

print(f"Entities loaded: {len(entities)}")
print(f"Relationships loaded: {len(relationships)}")


# ============================================================
# KEEP VALIDATED ENTITIES
# ============================================================

graph_entities = entities[
    entities["validation_status"].isin(
        ["ACCEPT", "REVIEW"]
    )
].copy()


# ============================================================
# CREATE ENTITY LOOKUPS
# ============================================================

surface_to_id = {}

canonical_to_id = {}

surface_to_canonical = {}

for _, row in graph_entities.iterrows():

    entity_id = row["entity_id"]

    surface = str(
        row["surface_form"]
    ).strip()

    canonical = str(
        row["canonical_name"]
    ).strip()

    surface_to_id[surface] = entity_id

    canonical_to_id[canonical] = entity_id

    surface_to_canonical[surface] = canonical


# ============================================================
# FUNCTION: FIND ENTITY ID
# ============================================================

def find_entity_id(name):

    name = str(name).strip()

    # Exact surface-form match
    if name in surface_to_id:
        return surface_to_id[name]

    # Canonical-name match
    if name in canonical_to_id:
        return canonical_to_id[name]

    return None


# ============================================================
# FUNCTION: NORMALIZE SOURCE
# ============================================================

def normalize_source(source):

    source = str(source).strip()

    entity_id = find_entity_id(source)

    if entity_id is not None:

        row = graph_entities[
            graph_entities["entity_id"] == entity_id
        ].iloc[0]

        return (
            entity_id,
            row["canonical_name"],
            row["entity_type"]
        )

    return (
        None,
        source,
        "UNKNOWN"
    )


# ============================================================
# BUILD GRAPH RELATIONSHIPS
# ============================================================

graph_relationships = []

for _, row in relationships.iterrows():

    # --------------------------------------------------------
    # Skip rejected relationships
    # --------------------------------------------------------

    if row["validation_status"] == "REJECT":
        continue

    source = str(
        row["source_entity"]
    ).strip()

    target = str(
        row["target_entity"]
    ).strip()

    relation = str(
        row["relationship"]
    ).strip()

    # --------------------------------------------------------
    # Resolve source entity
    # --------------------------------------------------------

    source_id, source_canonical, source_type = (
        normalize_source(source)
    )

    # --------------------------------------------------------
    # Target
    # --------------------------------------------------------

    target_id = find_entity_id(target)

    if target_id is not None:

        target_row = graph_entities[
            graph_entities["entity_id"] == target_id
        ].iloc[0]

        target_name = target_row["canonical_name"]
        target_type = target_row["entity_type"]

    else:

        # Target is a concept/resource rather than
        # a formally extracted entity.

        target_name = target
        target_type = "CONCEPT"

    # --------------------------------------------------------
    # Special case: unresolved source
    # --------------------------------------------------------

    if source_id is None:

        source_status = "UNRESOLVED"

    else:

        source_status = "RESOLVED"

    # --------------------------------------------------------
    # Create graph relationship
    # --------------------------------------------------------

    graph_relationships.append({

        "source_entity_id": source_id,

        "source_entity": source_canonical,

        "source_type": source_type,

        "relationship": relation,

        "target_entity_id": target_id,

        "target_entity": target_name,

        "target_type": target_type,

        "source_status": source_status,

        "original_source": source,

        "original_target": target,

        "validation_status":
            row["validation_status"],

        "validation_reason":
            row["validation_reason"],

        "source_document":
            row.get("title", ""),

        "source_doc_id":
            row.get("doc_id", ""),

        "source_chunk_id":
            row.get("chunk_id", ""),

        "evidence":
            row.get("evidence", ""),

        "confidence":
            row.get("confidence", ""),

        "extraction_method":
            row.get("extraction_method", "")

    })


# ============================================================
# DATAFRAME
# ============================================================

graph_relationships_df = pd.DataFrame(
    graph_relationships
)


# ============================================================
# CSM SPECIAL CHECK
# ============================================================

csm_rows = graph_relationships_df[
    (graph_relationships_df["original_source"].str.strip() == "CSM")
    & (graph_relationships_df["source_status"] == "UNRESOLVED")
]

if len(csm_rows) > 0:

    print()
    print("=" * 70)
    print("UNRESOLVED SOURCE ENTITIES")
    print("=" * 70)

    for _, row in csm_rows.iterrows():

        print(
            f"CSM --[{row['relationship']}]--> "
            f"{row['target_entity']}"
        )


# ============================================================
# RESULTS
# ============================================================

print()
print("=" * 70)
print("GRAPH-READY DATA RESULTS")
print("=" * 70)

print()
print(f"Graph entities: {len(graph_entities)}")

print(
    f"Graph relationships: "
    f"{len(graph_relationships_df)}"
)


# ============================================================
# ENTITY TYPES
# ============================================================

print()
print("Entity type distribution:")

print(
    graph_entities["entity_type"]
    .value_counts()
)


# ============================================================
# RELATIONSHIP TYPES
# ============================================================

print()
print("Relationship type distribution:")

print(
    graph_relationships_df["relationship"]
    .value_counts()
)


# ============================================================
# TARGET TYPES
# ============================================================

print()
print("Target type distribution:")

print(
    graph_relationships_df["target_type"]
    .value_counts()
)


# ============================================================
# SOURCE RESOLUTION
# ============================================================

print()
print("Source resolution:")

print(
    graph_relationships_df["source_status"]
    .value_counts()
)


# ============================================================
# SHOW GRAPH RELATIONSHIPS
# ============================================================

print()
print("=" * 70)
print("GRAPH-READY RELATIONSHIPS")
print("=" * 70)

for _, row in graph_relationships_df.iterrows():

    print(
        f"{row['source_entity']} "
        f"--[{row['relationship']}]--> "
        f"{row['target_entity']} "
        f"| {row['target_type']}"
    )


# ============================================================
# SAVE ENTITY FILE
# ============================================================

graph_entities.to_csv(
    OUTPUT_ENTITIES,
    index=False
)


# ============================================================
# SAVE RELATIONSHIP FILE
# ============================================================

graph_relationships_df.to_csv(
    OUTPUT_RELATIONSHIPS,
    index=False
)


# ============================================================
# FINAL
# ============================================================

print()
print("=" * 70)
print("FILES SAVED")
print("=" * 70)

print(
    f"Entities: {OUTPUT_ENTITIES}"
)

print(
    f"Relationships: {OUTPUT_RELATIONSHIPS}"
)

print("=" * 70)