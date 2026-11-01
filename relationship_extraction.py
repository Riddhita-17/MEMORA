import pandas as pd
import re


# ============================================================
# PATHS
# ============================================================

INPUT_FILE = "data/MEMORA_chunks.parquet"
OUTPUT_FILE = "data/MEMORA_relationships_test.csv"


# ============================================================
# NORMALIZATION
# ============================================================

def normalize_text(text):

    text = str(text)

    replacements = {
        "responsiblefor": "responsible for",
        "workingon": "working on",
        "workedon": "worked on",
        "assignedto": "assigned to",
        "partof": "part of",
        "managedby": "managed by",
        "triageof": "triage of",
        "customerfacing": "customer-facing",
        "APIcontract": "API contract",
    }

    for old, new in replacements.items():

        text = re.sub(
            rf"\b{re.escape(old)}\b",
            new,
            text,
            flags=re.IGNORECASE
        )

    # Markdown
    text = re.sub(r"\*\*", "", text)

    # Normalize whitespace
    text = re.sub(r"[ \t]+", " ", text)

    # Remove literal escaped newline
    text = text.replace(r"\n", " ")

    return text.strip()


# ============================================================
# SOURCE ENTITY PATTERNS
# ============================================================
#
# IMPORTANT:
#
# DO NOT compile these with re.IGNORECASE.
#
# Entity matching remains case-sensitive.
# This prevents:
#
#   gateway admission layer
#   runtime still
#   tokens The following
#   motion and who
#
# from becoming entities.
# ============================================================

SOURCE_PATTERNS = [

    # --------------------------------------------------------
    # Specific organizational entities
    # --------------------------------------------------------

    r"Platform Control Plane\s*\+\s*Routing",

    r"Fleet/Infrastructure\s*\([^)]*\)",

    r"Solution Engineer\s*\([^)]*\)",

    r"Incident Commander\s*\([^)]*\)",

    r"Model Owner\s*\([^)]*\)",

    r"Finance\s*\([^)]*\)",

    r"Secondary\s*\([^)]*\)",

    r"SRE on-call",

    r"Customer Success",

    r"Billing Engineering",

    r"People Ops",

    r"Applied ML team",

    r"ML teams",

    r"Platform SRE",

    r"Release/Infra oncall",

    r"Commercial counsel",

    r"Procurement lead",

    r"Bridge Operator",

    r"Serving Runtime",

    # --------------------------------------------------------
    # Named teams / services
    # --------------------------------------------------------

    r"eng-applied-ml",

    r"router-admin",

    r"Infra team",

    r"Infrastructure",

    r"Engineering",

    r"Support",

    r"CSM",

    r"Gateway",

    r"Routing",

    r"Runtime",

    r"Standards",

    r"RevRec",

    r"SRE",

    r"Oncall",

    r"On-call",

    r"Customer",

    r"Redwood",

    # --------------------------------------------------------
    # Person names
    #
    # IMPORTANT:
    # Capitalization is intentional.
    # --------------------------------------------------------

    r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}",
]


# Longest first
SOURCE_PATTERNS = sorted(
    SOURCE_PATTERNS,
    key=len,
    reverse=True
)


SOURCE_PATTERN = (
    r"(?P<source>"
    + "(?:" + "|".join(SOURCE_PATTERNS) + ")"
    + r")"
)


# ============================================================
# RELATIONSHIP PATTERNS
# ============================================================
#
# Relationship words are case-insensitive.
# Source entities remain case-sensitive because SOURCE_PATTERN
# itself is NOT compiled with global re.IGNORECASE.
# ============================================================

PATTERNS = [

    # ========================================================
    # RESPONSIBLE_FOR
    # ========================================================

    (
        "RESPONSIBLE_FOR",
        re.compile(
            SOURCE_PATTERN
            + r"\s*:\s*(?i:responsible\s+for)\s+"
            + r"(?P<target>.+?)(?=$|\n)"
        )
    ),

    (
        "RESPONSIBLE_FOR",
        re.compile(
            SOURCE_PATTERN
            + r"\s+(?i:is|are)\s+(?i:responsible\s+for)\s+"
            + r"(?P<target>.+?)(?=$|\n)"
        )
    ),


    # ========================================================
    # OWNS
    # ========================================================

    (
        "OWNS",
        re.compile(
            SOURCE_PATTERN
            + r"\s*:\s*(?i:owns)\s+"
            + r"(?P<target>.+?)(?=$|\n)"
        )
    ),

    (
        "OWNS",
        re.compile(
            SOURCE_PATTERN
            + r"\s+(?i:owns)\s+"
            + r"(?P<target>.+?)(?=$|\n)"
        )
    ),

    (
        "OWNS",
        re.compile(
            SOURCE_PATTERN
            + r"\s+(?i:is\s+the\s+owner\s+of)\s+"
            + r"(?P<target>.+?)(?=$|\n)"
        )
    ),


    # ========================================================
    # MANAGES
    # ========================================================

    (
        "MANAGES",
        re.compile(
            r"(?P<source>router-admin)"
            r"\s*:\s*(?i:service\s+that\s+manages)\s+"
            r"(?P<target>.+?)(?=$|\n)"
        )
    ),

    (
        "MANAGES",
        re.compile(
            SOURCE_PATTERN
            + r"\s+(?i:manages)\s+"
            + r"(?P<target>.+?)(?=$|\n)"
        )
    ),


    # ========================================================
    # WORKS_ON
    # ========================================================

    (
        "WORKS_ON",
        re.compile(
            SOURCE_PATTERN
            + r"\s+(?i:works\s+on)\s+"
            + r"(?P<target>.+?)(?=$|\n)"
        )
    ),

    (
        "WORKS_ON",
        re.compile(
            SOURCE_PATTERN
            + r"\s+(?i:worked\s+on)\s+"
            + r"(?P<target>.+?)(?=$|\n)"
        )
    ),


    # ========================================================
    # ATTENDED
    # ========================================================

    (
        "ATTENDED",
        re.compile(
            SOURCE_PATTERN
            + r"\s+(?i:attended)\s+"
            + r"(?P<target>.+?)(?=$|\n)"
        )
    ),

    (
        "ATTENDED",
        re.compile(
            SOURCE_PATTERN
            + r"\s+(?i:participated\s+in)\s+"
            + r"(?P<target>.+?)(?=$|\n)"
        )
    ),


    # ========================================================
    # PART_OF
    # ========================================================

    (
        "PART_OF",
        re.compile(
            SOURCE_PATTERN
            + r"\s+(?i:is|are)\s+(?i:part\s+of)\s+"
            + r"(?P<target>.+?)(?=$|\n)"
        )
    ),
]


# ============================================================
# SEGMENTATION
# ============================================================

def split_segments(text):

    text = normalize_text(text)

    # --------------------------------------------------------
    # Bullets
    # --------------------------------------------------------

    text = re.sub(
        r"\s*[-•*]\s+",
        "\n",
        text
    )

    # --------------------------------------------------------
    # Sentence boundaries
    # --------------------------------------------------------

    text = re.sub(
        r"(?<=[.!?])\s+(?=[A-Z])",
        "\n",
        text
    )

    # --------------------------------------------------------
    # Strong clause boundaries
    # --------------------------------------------------------

    text = re.sub(
        r"\s+\b(?:while|although|unless|because)\b\s+",
        "\n",
        text,
        flags=re.IGNORECASE
    )

    segments = []

    for line in text.splitlines():

        line = line.strip()

        if len(line) < 8:
            continue

        segments.append(line)

    return segments


# ============================================================
# CLEAN SOURCE
# ============================================================

def clean_source(source):

    source = source.strip()

    # Markdown
    source = re.sub(
        r"[*#`]+",
        "",
        source
    )

    # Normalize whitespace
    source = re.sub(
        r"\s+",
        " ",
        source
    )

    # --------------------------------------------------------
    # Specific normalizations
    # --------------------------------------------------------

    if source.lower() == "redwood still":
        source = "Redwood"

    if source.lower() == "runtime still":
        return ""

    if source.lower() == "oncall primary":
        source = "Oncall Primary"

    # --------------------------------------------------------
    # Parentheses
    # --------------------------------------------------------

    if source.count("(") != source.count(")"):
        return ""

    # --------------------------------------------------------
    # Trailing connectors
    # --------------------------------------------------------

    source = re.sub(
        r"\s+(?:is|are|was|were|and|or|but)$",
        "",
        source,
        flags=re.IGNORECASE
    )

    return source.strip()


# ============================================================
# CLEAN TARGET
# ============================================================

def clean_target(target):
    target = target.strip()

    # Remove Markdown/list symbols.
    target = re.sub(r"^[-•*:#\s]+", "", target)

    # Replace literal escaped newlines.
    target = target.replace(r"\n", " ")

    # Common concatenation errors.
    replacements = {
        r"processesand": "processes and",
        r"correctnessand": "correctness and",
        r"cost,and": "cost, and",
        r"andcan": "and can",
        r"mayhave": "may have",
        r"regionresidency": "region residency",
        r"platformcomponents": "platform components",
        r"server[- ]side": "server-side",
    }

    for old, new in replacements.items():
        target = re.sub(old, new, target, flags=re.IGNORECASE)

    # Remove known heading contamination.
    # Example: "project namespace) Access request lifecycle: 1"
    target = re.split(
        r"\)\s+(?:Access request lifecycle|Common templates)\b",
        target,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]

    # Remove continuation clauses.
    target = re.split(
        r",\s*(?:so|therefore|which|and then)\b",
        target,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]

    target = re.split(
        r"\s+(?:while|although|unless|because)\b",
        target,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]

    # Remove "based on..." continuation.
    target = re.sub(
        r"\s+based\s+on.*$",
        "",
        target,
        flags=re.IGNORECASE,
    )

    # Remove common heading contamination.
    target = re.split(
        r"\s+Cutover\s+from\b",
        target,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]

    # Remove transcript contamination.
    target = re.split(
        r",\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\s+"
        r"(?:is|are|works|worked|runs|leads|leads\s+the)\b",
        target,
        maxsplit=1,
    )[0]

    # Remove a trailing closing parenthesis when it is
    # leftover punctuation from contaminated source text.
    # Remove a stray closing parenthesis at the end.
    if target.rstrip().endswith(")"):
        target = target.rstrip()[:-1].rstrip()

    # Remove trailing punctuation and normalize whitespace.
    target = target.rstrip(" :;,.")
    target = re.sub(r"\s+", " ", target)

    target = re.sub(r"\)$", "", target.rstrip())

    return target.strip()


# ============================================================
# SOURCE VALIDATION
# ============================================================

def valid_source(source):

    if not source:
        return False

    source = source.strip()
    lower = source.lower()

    invalid_exact = {

        "who",
        "what",
        "where",
        "when",
        "why",
        "how",

        "it",
        "this",
        "that",

        "we",
        "our",
        "you",
        "your",
        "they",
        "their",

        "someone",
        "something",

        "person",
        "owner",
        "owners",

        "team",
        "service",

        "tokens",
        "outputs",

        "motion",
    }

    if lower in invalid_exact:
        return False

    invalid_prefixes = (

        "who ",
        "what ",
        "where ",
        "when ",
        "why ",
        "how ",

        "we ",
        "our ",
        "you ",
        "your ",

        "they ",
        "their ",

        "it ",
        "this ",
        "that ",

        "but ",
        "and ",
        "while ",
        "although ",
        "unless ",
        "because ",

        "create ",
        "created ",
        "add ",
        "added ",

        "used ",
        "using ",

        "have ",
        "has ",
        "had ",

        "need ",
        "needs ",

        "must ",
        "should ",
        "could ",
        "would ",
        "might ",

        "redwood still ",

        "gcp (",

        "runtime still",

        "motion and who",

        "gateway admission",

        "continuous batching",
    )

    if lower.startswith(invalid_prefixes):
        return False

    if "?" in source:
        return False

    # Date-like source
    if re.match(
        r"^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b",
        lower
    ):
        return False

    if len(source.split()) > 8:
        return False

    if source.count("(") != source.count(")"):
        return False

    return True


# ============================================================
# TARGET VALIDATION
# ============================================================

def valid_target(target):

    if not target:
        return False

    target = target.strip()
    lower = target.lower()

    # Reject confirmed extraction artifacts from the current dataset.
    if lower in {
        "a shared control plane component",
        "project namespace",
    }:
        return False

    if lower in {
        "it",
        "this",
        "that",
        "something",
        "someone",
        "what",
        "who",
        "a",
        "an",
        "the",
    }:
        return False

    if lower.startswith(
        (
            "who ",
            "what ",
            "where ",
            "when ",
            "why ",
            "how ",
        )
    ):
        return False

    if "?" in target:
        return False

    if lower in {
        "based on",
        "based on:",
        "the following",
    }:
        return False

    # Reject obvious parser fragments
    if lower.startswith(
        (
            "tokens the following",
            "outputs when they",
        )
    ):
        return False

    if len(target) > 150:
        return False

    if len(target.split()) > 25:
        return False

    return True


# ============================================================
# RELATION-SPECIFIC VALIDATION
# ============================================================

def relation_is_valid(
    relation,
    source,
    target
):

    source_lower = source.lower()
    target_lower = target.lower()

    # ========================================================
    # MANAGES
    # ========================================================

    if relation == "MANAGES":

        allowed = {
            "router-admin",
            "infra team",
            "infrastructure",
            "platform sre",
            "sre",
            "sre on-call",
            "engineering",
            "billing engineering",
            "people ops",
        }

        if source_lower not in allowed:
            return False

    # ========================================================
    # WORKS_ON
    # ========================================================

    if relation == "WORKS_ON":

        # Engineering is intentionally excluded because
        # "engineering works on the long-term fix" is too vague.
        if source_lower in {
            "engineering",
            "runtime",
            "customer",
            "motion",
        }:
            return False

        if target_lower in {
            "a",
            "an",
            "the",
            "purchase",
            "pool",
            "our side",
            "our",
            "similar stack",
        }:
            return False

        if target_lower.startswith(
            (
                "a similar stack",
                "customer-managed",
                "patch so",
                "launch day",
                "the long-term fix",
            )
        ):
            return False

    # ========================================================
    # PART_OF
    # ========================================================

    if relation == "PART_OF":

        # These were parser artifacts in the current dataset.
        if source_lower in {
            "who",
            "what",
            "it",
            "this",
            "that",
            "tokens",
            "outputs",
            "tier",
        }:
            return False

        if target_lower.startswith(
            (
                "the following",
                "the model's generated output",
                "the model’s generated output",
            )
        ):
            return False

    # ========================================================
    # RESPONSIBLE_FOR
    # ========================================================

    if relation == "RESPONSIBLE_FOR":

        if source_lower in {
            "who",
            "what",
            "it",
            "this",
            "that",
            "customer",
        }:
            return False

    # ========================================================
    # ATTENDED
    # ========================================================

    if relation == "ATTENDED":

        if source_lower in {
            "customer",
            "gateway",
            "routing",
            "runtime",
        }:
            return False

    # ========================================================
    # Common target rejection
    # ========================================================

    if target_lower.startswith(
        (
            "who ",
            "what ",
            "where ",
            "when ",
            "why ",
            "how ",
        )
    ):
        return False

    return True


# ============================================================
# EXTRACTION
# ============================================================

def extract_review_relationships(df):

    results = []

    required_phrases = [
        "Customer communications MUST be reviewed by:",
        "Customer Success owner for the account",
        "Product Manager for inference"
    ]

    for _, row in df.iterrows():

        content = normalize_text(row["content"])

        if not all(
            phrase.lower() in content.lower()
            for phrase in required_phrases
        ):
            continue

        match = re.search(
            r"Approvals\s+Customer communications MUST be reviewed by:"
            r".*?(?=Templates\s*\(snippets\)|$)",
            content,
            flags=re.IGNORECASE | re.DOTALL
        )

        if not match:
            continue

        evidence = match.group(0)

        reviewers = [
            "Customer Success",
            "Product Manager for inference"
        ]

        if re.search(
            r"For Private customers in regulated environments,"
            r"\s*also require Security review",
            evidence,
            flags=re.IGNORECASE
        ):
            reviewers.append("Security")

        for reviewer in reviewers:
            results.append({
                "chunk_id": row["chunk_id"],
                "doc_id": row["doc_id"],
                "source_type": row["source_type"],
                "title": row["title"],
                "source_entity": reviewer,
                "relationship": "REVIEWS",
                "target_entity": "customer communications",
                "confidence": "HIGH",
                "extraction_method": "context_aware_review_extraction",
                "evidence": evidence
            })

    return pd.DataFrame(results)


def extract_relationships(df):

    results = []

    seen = set()

    for _, row in df.iterrows():

        content = normalize_text(
            row["content"]
        )

        segments = split_segments(
            content
        )

        for segment in segments:

            for relation, pattern in PATTERNS:

                for match in pattern.finditer(segment):

                    source = clean_source(
                        match.group("source")
                    )

                    target = clean_target(
                        match.group("target")
                    )

                    # ------------------------------------------------
                    # Validation
                    # ------------------------------------------------

                    if not valid_source(source):
                        continue

                    if not valid_target(target):
                        continue

                    if not relation_is_valid(
                        relation,
                        source,
                        target
                    ):
                        continue

                    # ------------------------------------------------
                    # Avoid identical entities
                    # ------------------------------------------------

                    if source.lower() == target.lower():
                        continue

                    # ------------------------------------------------
                    # Deduplicate
                    # ------------------------------------------------

                    key = (
                        str(row["doc_id"]),
                        source.lower(),
                        relation,
                        target.lower()
                    )

                    if key in seen:
                        continue

                    seen.add(key)

                    # ------------------------------------------------
                    # Confidence
                    # ------------------------------------------------

                    if relation in {
                        "OWNS",
                        "RESPONSIBLE_FOR",
                        "MANAGES",
                    }:
                        confidence = "HIGH"
                    else:
                        confidence = "MEDIUM"

                    # ------------------------------------------------
                    # Store
                    # ------------------------------------------------

                    results.append({

                        "chunk_id":
                            row["chunk_id"],

                        "doc_id":
                            row["doc_id"],

                        "source_type":
                            row["source_type"],

                        "title":
                            row["title"],

                        "source_entity":
                            source,

                        "relationship":
                            relation,

                        "target_entity":
                            target,

                        "confidence":
                            confidence,

                        "extraction_method":
                            "high_precision_regex",

                        "evidence":
                            segment
                    })

    base_df = pd.DataFrame(results)
    review_df = extract_review_relationships(df)

    return pd.concat(
        [base_df, review_df],
        ignore_index=True
    )


# ============================================================
# MAIN
# ============================================================

print("Loading chunks...")

df = pd.read_parquet(
    INPUT_FILE
)

print(
    f"Total chunks: {len(df)}"
)

print(
    "\nRunning high-precision relationship extraction..."
)

relationships_df = extract_relationships(
    df
)

print(
    f"Processed all {len(df)} chunks."
)


# ============================================================
# RESULTS
# ============================================================

print(
    "\nEXTRACTION RESULTS"
)

print(
    "------------------"
)

print(
    f"Total relationships: "
    f"{len(relationships_df)}"
)


if not relationships_df.empty:

    print(
        "\nRelationship counts:"
    )

    print(
        relationships_df[
            "relationship"
        ].value_counts()
    )

    print(
        "\nEXTRACTED TRIPLES\n"
    )

    for _, row in relationships_df.iterrows():

        print(
            f"{row['source_entity']} "
            f"--[{row['relationship']}]--> "
            f"{row['target_entity']}"
        )

        print(
            f"Confidence: "
            f"{row['confidence']}"
        )

        print(
            f"Title: "
            f"{row['title']}"
        )

        print(
            f"Evidence: "
            f"{row['evidence']}"
        )

        print(
            "-" * 70
        )

else:

    print(
        "No relationships extracted."
    )


# ============================================================
# SAVE
# ============================================================

relationships_df.to_csv(
    OUTPUT_FILE,
    index=False
)

print(
    f"\nSaved: {OUTPUT_FILE}"
)