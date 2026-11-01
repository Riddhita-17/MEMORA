
import pandas as pd
import re
from pathlib import Path

# ============================================================
# PATHS
# ============================================================

INPUT_FILE = Path("data/MEMORA_entities.csv")
OUTPUT_FILE = Path("data/MEMORA_entities_validated.csv")

# ============================================================
# VALID ENTITY TYPES
# ============================================================

VALID_TYPES = {
    "ROLE",
    "DEPARTMENT",
    "TECHNOLOGY",
    "ACTOR",
    "ORGANIZATION",
    "PERSON",
}

INVALID_EXACT = {
    "a shared control plane component)",
    "project namespace) access request lifecycle: 1",
    "who gets in",
    "where it goes",
    "what can actually execute",
}

# Explicitly reviewed entity IDs.
# These are safe to accept only when their canonical names
# match the expected names below.
APPROVED_CANONICAL_NAMES = {
    "E001": "Solution Engineer",
    "E003": "Incident Commander",
    "E004": "Model Owner",
    "E011": "Finance (RevRec)",
}

# Composite entities that need human review.
REVIEW_ENTITY_IDS = {"E006", "E018"}


def validate_entity(row):
    entity_id = str(row["entity_id"]).strip()
    surface = str(row["surface_form"]).strip()
    canonical = str(row["canonical_name"]).strip()
    entity_type = str(row["entity_type"]).strip()

    if entity_type not in VALID_TYPES:
        return "REJECT", "invalid_entity_type"

    if not canonical or canonical.lower() == "nan":
        return "REJECT", "empty_entity"

    if canonical.lower() in INVALID_EXACT:
        return "REJECT", "extraction_artifact"

    if "?" in canonical:
        return "REJECT", "question_fragment"

    if len(canonical.split()) > 10:
        return "REVIEW", "too_long"

    # Only accept reviewed IDs when the expected canonical
    # name matches exactly. Do not approve by ID alone.
    if entity_id in APPROVED_CANONICAL_NAMES:
        expected = APPROVED_CANONICAL_NAMES[entity_id]
        if canonical == expected:
            return "ACCEPT", "approved_canonical_entity"
        return "REVIEW", "canonical_name_mismatch"

    if entity_id in REVIEW_ENTITY_IDS:
        return "REVIEW", "composite_entity_requires_manual_review"

    # Parentheses alone should not cause a review.
    # A clean canonical name may be accepted even when its
    # original surface form includes an abbreviation/qualifier.
    if "(" in surface or ")" in surface:
        if canonical != surface:
            return "ACCEPT", "normalized_composite_name"
        return "REVIEW", "composite_entity_requires_manual_review"

    # Handle other combined names conservatively.
    if "+" in canonical or "/" in canonical:
        return "REVIEW", "combined_entity_requires_manual_review"

    return "ACCEPT", "valid"


def main():
    print("Loading entities...")

    df = pd.read_csv(INPUT_FILE).fillna({
        "entity_id": "",
        "surface_form": "",
        "canonical_name": "",
        "entity_type": "",
        "confidence": "",
        "source_relationship": "",
        "source_document": "",
        "source_doc_id": "",
        "normalization_method": "",
    })

    print(f"Total entities loaded: {len(df)}")

    results = []

    for _, row in df.iterrows():
        status, reason = validate_entity(row)

        results.append({
            "entity_id": row["entity_id"],
            "surface_form": row["surface_form"],
            "canonical_name": row["canonical_name"],
            "entity_type": row["entity_type"],
            "confidence": row["confidence"],
            "composite_entity": row["composite_entity"],
            "validation_status": status,
            "validation_reason": reason,
            "source_relationship": row["source_relationship"],
            "source_document": row["source_document"],
            "source_doc_id": row["source_doc_id"],
            "normalization_method": row["normalization_method"],
        })

    validated = pd.DataFrame(results)

    print("\nENTITY VALIDATION RESULTS")
    print("=" * 50)
    print(f"Total entities: {len(validated)}")
    print("\nStatus counts:")
    print(validated["validation_status"].value_counts(dropna=False))

    print("\nEntities requiring review:")
    review = validated[validated["validation_status"] == "REVIEW"]
    print(review[
        ["entity_id", "surface_form", "canonical_name",
         "entity_type", "validation_reason"]
    ].to_string(index=False))

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    validated.to_csv(OUTPUT_FILE, index=False)

    print(f"\nSaved: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
