import pandas as pd
import re


# ============================================================
# PATHS
# ============================================================

INPUT_FILE = "data/MEMORA_relationships_test.csv"
OUTPUT_FILE = "data/MEMORA_entities.csv"


# ============================================================
# ENTITY TYPE RULES
# ============================================================

ROLE_ENTITIES = {
    "solution engineer",
    "incident commander",
    "model owner",
    "sre on-call",
    "sre",
    "secondary",
}


DEPARTMENT_ENTITIES = {
    "support",
    "customer success",
    "billing engineering",
    "people ops",
    "partnerships",
    "standards",
    "infra team",
    "eng-applied-ml",
}


TECHNOLOGY_ENTITIES = {
    "gateway",
    "routing",
    "runtime",
    "serving runtime",
    "router-admin",
    "platform control plane + routing",
}


ORGANIZATION_ENTITIES = {
    "redwood",
}


ACTOR_ENTITIES = {
    "customer",
}


PERSON_ENTITIES = {
    "kevin",
}


# ============================================================
# NORMALIZATION
# ============================================================

def normalize_entity(entity):

    entity = str(entity).strip()

    # Remove markdown
    entity = re.sub(r"[*#`]+", "", entity)

    # Normalize whitespace
    entity = re.sub(r"\s+", " ", entity)

    # Remove trailing punctuation only
    entity = entity.rstrip(" :;,.")

    return entity.strip()


# ============================================================
# CANONICAL NAME
# ============================================================

def canonical_name(entity):

    normalized = normalize_entity(entity)

    lower = normalized.lower()

    aliases = {

        "incident commander (ic)": "Incident Commander",

        "solution engineer (se)": "Solution Engineer",

        "model owner (secondary)": "Model Owner",

        # Keep the role name but preserve the original
        # surface form separately.
        "secondary (sam)": "Secondary",

        # SRE on-call is normalized to SRE role.
        "sre on-call": "SRE",

    }

    if lower in aliases:
        return aliases[lower]

    # Preserve Finance (RevRec)
    # because RevRec contains useful organizational context.
    if lower == "finance (revrec)":
        return "Finance (RevRec)"

    return normalized


# ============================================================
# ENTITY TYPE
# ============================================================

def classify_entity(entity):

    canonical = canonical_name(entity)
    lower = canonical.lower()

    # --------------------------------------------------------
    # ROLE
    # --------------------------------------------------------

    if lower in ROLE_ENTITIES:
        return "ROLE"

    # --------------------------------------------------------
    # DEPARTMENT
    # --------------------------------------------------------

    if lower in DEPARTMENT_ENTITIES:
        return "DEPARTMENT"

    if lower == "finance (revrec)":
        return "DEPARTMENT"

    if lower.startswith("fleet/infrastructure"):
        return "DEPARTMENT"

    # --------------------------------------------------------
    # TECHNOLOGY
    # --------------------------------------------------------

    if lower in TECHNOLOGY_ENTITIES:
        return "TECHNOLOGY"

    # --------------------------------------------------------
    # ORGANIZATION
    # --------------------------------------------------------

    if lower in ORGANIZATION_ENTITIES:
        return "ORGANIZATION"

    # --------------------------------------------------------
    # ACTOR
    # --------------------------------------------------------

    if lower in ACTOR_ENTITIES:
        return "ACTOR"

    # --------------------------------------------------------
    # PERSON
    # --------------------------------------------------------

    if lower in PERSON_ENTITIES:
        return "PERSON"

    return None


# ============================================================
# ENTITY VALIDATION
# ============================================================

def valid_entity(entity):

    if not entity:
        return False

    entity = entity.strip()
    lower = entity.lower()

    invalid_exact = {

        "a shared control plane component)",

        "project namespace) access request lifecycle: 1",

        "who gets in",

        "where it goes",

        "what can actually execute",

    }

    if lower in invalid_exact:
        return False

    if "?" in entity:
        return False

    # Reject extremely long sentence-like candidates.
    if len(entity.split()) > 10:
        return False

    return True


# ============================================================
# COMPOSITE ENTITY DETECTION
# ============================================================

def is_composite_entity(entity):

    entity_lower = entity.lower()

    # Parenthetical information
    if "(" in entity and ")" in entity:
        return True

    # Explicit combined technical entity
    if " + " in entity:
        return True

    # Slash-based organizational combination
    if "/" in entity:
        return True

    return False


# ============================================================
# ENTITY CONFIDENCE
# ============================================================

def entity_confidence(entity_type):

    # These are currently based on explicit
    # high-precision source entities.

    if entity_type in {
        "ROLE",
        "DEPARTMENT",
        "TECHNOLOGY",
        "ORGANIZATION",
        "PERSON",
        "ACTOR",
    }:
        return "HIGH"

    return "MEDIUM"


# ============================================================
# COLLECT ENTITY RECORDS
# ============================================================

def collect_entities(df):

    records = {}

    # ========================================================
    # Process relationship rows
    # ========================================================

    for _, row in df.iterrows():

        source = normalize_entity(
            row["source_entity"]
        )

        if not valid_entity(source):
            continue

        canonical = canonical_name(source)

        entity_type = classify_entity(
            canonical
        )

        if entity_type is None:
            continue

        key = (
            canonical.lower(),
            entity_type
        )

        # ----------------------------------------------------
        # Create entity if not already present
        # ----------------------------------------------------

        if key not in records:

            records[key] = {

                "entity_id":
                    f"E{len(records) + 1:03d}",

                "surface_form":
                    source,

                "canonical_name":
                    canonical,

                "entity_type":
                    entity_type,

                "confidence":
                    entity_confidence(entity_type),

                "composite_entity":
                    is_composite_entity(source),

                "source_relationship":
                    row["relationship"],

                "source_document":
                    row["title"],

                "source_doc_id":
                    row["doc_id"],

                "normalization_method":
                    "rule_based",

            }

    return pd.DataFrame(
        records.values()
    )


# ============================================================
# MAIN
# ============================================================

print("Loading relationship data...")

df = pd.read_csv(
    INPUT_FILE
)

print(
    f"Total relationships: {len(df)}"
)

print(
    "\nExtracting and classifying entities..."
)

entities_df = collect_entities(df)


# ============================================================
# RESULTS
# ============================================================

print(
    "\nENTITY EXTRACTION V2 RESULTS"
)

print(
    "-----------------------------"
)

print(
    f"Unique entities: "
    f"{len(entities_df)}"
)


if not entities_df.empty:

    # --------------------------------------------------------
    # Entity type counts
    # --------------------------------------------------------

    print(
        "\nEntity type counts:"
    )

    print(
        entities_df[
            "entity_type"
        ].value_counts()
    )

    # --------------------------------------------------------
    # Composite entities
    # --------------------------------------------------------

    composite_count = (
        entities_df[
            "composite_entity"
        ].sum()
    )

    print(
        f"\nComposite entities: "
        f"{composite_count}"
    )

    # --------------------------------------------------------
    # Display entities
    # --------------------------------------------------------

    print(
        "\nEXTRACTED ENTITIES\n"
    )

    for _, row in entities_df.iterrows():

        print(
            f"{row['entity_id']} | "
            f"{row['surface_form']} | "
            f"{row['canonical_name']} | "
            f"{row['entity_type']} | "
            f"{row['confidence']}"
        )

else:

    print(
        "No entities extracted."
    )


# ============================================================
# SAVE
# ============================================================

entities_df.to_csv(
    OUTPUT_FILE,
    index=False
)

print(
    f"\nSaved: {OUTPUT_FILE}"
)