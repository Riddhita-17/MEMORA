import pandas as pd
import re

# ============================================================
# FILE PATHS
# ============================================================

RELATIONSHIP_FILE = "data/MEMORA_relationships_test.csv"
ENTITY_FILE = "data/MEMORA_entities_validated.csv"
OUTPUT_FILE = "data/MEMORA_relationships_validated.csv"


# ============================================================
# VALID RELATIONSHIP TYPES
# ============================================================

VALID_RELATIONS = {
    "WORKS_ON",
    "WORKS_IN",
    "MANAGES",
    "USES",
    "ATTENDED",
    "MADE_DECISION",
    "DOCUMENTED_IN",
    "PART_OF",
    "RELATED_TO",
    "OWNS",
    "RESPONSIBLE_FOR",
    "REVIEWS"
}


# ============================================================
# DEFINITELY CONTAMINATED TARGETS / FRAGMENTS
# ============================================================

CONTAMINATED_PATTERNS = [
    r"^project namespace\)",
    r"access request lifecycle",
]


# ============================================================
# LOAD DATA
# ============================================================

print("Loading relationship data...")
relationships = pd.read_csv(RELATIONSHIP_FILE)

print("Loading validated entities...")
entities = pd.read_csv(ENTITY_FILE)

print(f"Total relationships loaded: {len(relationships)}")
print(f"Total validated entities: {len(entities)}")


# ============================================================
# ENTITY LOOKUPS
# ============================================================

accepted_entities = entities[
    entities["validation_status"] == "ACCEPT"
]

review_entities = entities[
    entities["validation_status"] == "REVIEW"
]

accepted_surface = set(
    accepted_entities["surface_form"]
    .astype(str)
    .str.strip()
)

accepted_canonical = set(
    accepted_entities["canonical_name"]
    .astype(str)
    .str.strip()
)

review_surface = set(
    review_entities["surface_form"]
    .astype(str)
    .str.strip()
)

review_canonical = set(
    review_entities["canonical_name"]
    .astype(str)
    .str.strip()
)


# ============================================================
# NORMALIZATION
# ============================================================

def normalize_source(value):
    """
    Normalize source entity WITHOUT destroying
    legitimate parentheses.
    """

    if pd.isna(value):
        return ""

    value = str(value).strip()

    # Fix only clearly broken spacing.
    value = re.sub(r"\s+", " ", value)

    return value


def normalize_target(value):
    """
    Clean target text conservatively.
    """

    if pd.isna(value):
        return ""

    value = str(value).strip()

    value = re.sub(r"\s+", " ", value)

    # Remove only obvious trailing punctuation.
    value = value.rstrip(".,;")

    return value


# ============================================================
# SOURCE LOOKUP
# ============================================================

def check_source(source):

    if source in accepted_surface:
        return "ENTITY", "ACCEPT"

    if source in accepted_canonical:
        return "ENTITY", "ACCEPT"

    if source in review_surface:
        return "ENTITY", "REVIEW"

    if source in review_canonical:
        return "ENTITY", "REVIEW"

    return "UNKNOWN", "REVIEW"


# ============================================================
# TARGET CLASSIFICATION
# ============================================================

def classify_target(target):

    target_lower = target.lower().strip()

    # ----------------------------------------
    # Empty target
    # ----------------------------------------

    if not target:
        return "INVALID", "missing_target"

    # ----------------------------------------
    # Clearly contaminated fragments
    # ----------------------------------------

    for pattern in CONTAMINATED_PATTERNS:
        
        if re.search(pattern, target_lower):
            return "REVIEW", "contaminated_target_requires_reextraction"

    # ----------------------------------------
    # Known entity target
    # ----------------------------------------

    if target in accepted_surface:
        return "ENTITY", "known_entity"

    if target in accepted_canonical:
        return "ENTITY", "known_entity"

    if target in review_surface:
        return "ENTITY_REVIEW", "review_entity"

    if target in review_canonical:
        return "ENTITY_REVIEW", "review_entity"

    # ----------------------------------------
    # Obvious sentence contamination
    # ----------------------------------------

    if target_lower.startswith("when they"):
        return "CONTAMINATED", "sentence_fragment"

    if target_lower.startswith("so we can"):
        return "CONTAMINATED", "sentence_fragment"

    # ----------------------------------------
    # Very long sentence-like targets
    # ----------------------------------------

    if len(target.split()) > 25:
        return "REVIEW", "long_concept_target"

    # ----------------------------------------
    # Otherwise treat as concept/resource/action
    # ----------------------------------------

    return "CONCEPT", "valid_concept_target"


# ============================================================
# VALIDATE RELATIONSHIPS
# ============================================================

validated_rows = []


for _, row in relationships.iterrows():

    source = normalize_source(
        row.get("source_entity", "")
    )

    target = normalize_target(
        row.get("target_entity", "")
    )

    relation = str(
        row.get("relationship", "")
    ).strip()

    status = "ACCEPT"
    reason = "valid"

    # ========================================================
    # SOURCE
    # ========================================================

    source_type, source_status = check_source(source)

    if source_type == "UNKNOWN":

        status = "REVIEW"
        reason = "source_not_in_entity_table"

    elif source_status == "REVIEW":

        status = "REVIEW"
        reason = "source_is_review_entity"

    # ========================================================
    # RELATIONSHIP TYPE
    # ========================================================

    if relation not in VALID_RELATIONS:

        status = "REJECT"
        reason = "invalid_relationship_type"

    # ========================================================
    # TARGET
    # ========================================================

    target_type, target_reason = classify_target(target)

    if target_type == "INVALID":

        status = "REJECT"
        reason = target_reason

    elif target_type == "CONTAMINATED":

        status = "REJECT"
        reason = target_reason

    elif target_type == "ENTITY_REVIEW":

        status = "REVIEW"
        reason = "target_is_review_entity"

    elif target_type == "REVIEW":

        status = "REVIEW"
        reason = target_reason

    elif target_type == "CONCEPT":

        # Valid concept target.
        # Do NOT reject just because it isn't
        # present in the entity table.

        if status == "ACCEPT":
            status = "ACCEPT"
            reason = "valid_concept_target"

    # ========================================================
    # CREATE OUTPUT ROW
    # ========================================================

    new_row = row.copy()

    new_row["source_entity"] = source
    new_row["target_entity"] = target

    new_row["target_type"] = target_type

    new_row["validation_status"] = status
    new_row["validation_reason"] = reason

    validated_rows.append(new_row)


# ============================================================
# DATAFRAME
# ============================================================

validated_df = pd.DataFrame(validated_rows)


# ============================================================
# RESULTS
# ============================================================

print()
print("=" * 70)
print("RELATIONSHIP VALIDATION V2 RESULTS")
print("=" * 70)

print()
print(f"Total relationships: {len(validated_df)}")


# ============================================================
# STATUS COUNTS
# ============================================================

print()
print("Validation status:")
print(
    validated_df["validation_status"]
    .value_counts()
)


# ============================================================
# TARGET TYPE COUNTS
# ============================================================

print()
print("Target types:")
print(
    validated_df["target_type"]
    .value_counts()
)


# ============================================================
# VALIDATION REASONS
# ============================================================

print()
print("Validation reasons:")
print(
    validated_df["validation_reason"]
    .value_counts()
)


# ============================================================
# ACCEPTED RELATIONSHIPS
# ============================================================

print()
print("=" * 70)
print("ACCEPTED RELATIONSHIPS")
print("=" * 70)

accepted = validated_df[
    validated_df["validation_status"] == "ACCEPT"
]

for _, row in accepted.iterrows():

    print(
        f"{row['source_entity']} "
        f"--[{row['relationship']}]--> "
        f"{row['target_entity']} "
        f"| {row['target_type']}"
    )


# ============================================================
# REVIEW RELATIONSHIPS
# ============================================================

print()
print("=" * 70)
print("RELATIONSHIPS REQUIRING REVIEW")
print("=" * 70)

review = validated_df[
    validated_df["validation_status"] == "REVIEW"
]

for _, row in review.iterrows():

    print(
        f"{row['source_entity']} "
        f"--[{row['relationship']}]--> "
        f"{row['target_entity']} "
        f"| {row['validation_reason']}"
    )


# ============================================================
# REJECTED RELATIONSHIPS
# ============================================================

print()
print("=" * 70)
print("REJECTED RELATIONSHIPS")
print("=" * 70)

rejected = validated_df[
    validated_df["validation_status"] == "REJECT"
]

for _, row in rejected.iterrows():

    print(
        f"{row['source_entity']} "
        f"--[{row['relationship']}]--> "
        f"{row['target_entity']} "
        f"| {row['validation_reason']}"
    )


# ============================================================
# SAVE
# ============================================================

validated_df.to_csv(
    OUTPUT_FILE,
    index=False
)

print()
print("=" * 70)
print(f"Saved: {OUTPUT_FILE}")
print("=" * 70)