import contextlib
import csv
import io

import hybrid_retrieval as hr


TESTS = [
    {
        "id": 1,
        "question": "Who owns customer updates for Hosted or self-serve accounts?",
        "expected": ["Support"],
        "abstain": False
    },
    {
        "id": 2,
        "question": "Who owns account-specific communications for Dedicated customers?",
        "expected": ["Customer Success"],
        "abstain": False
    },
    {
        "id": 3,
        "question": "Who owns customer updates for Private accounts?",
        "expected": ["CSM"],
        "abstain": False
    },
    {
        "id": 4,
        "question": "Who owns the decision to rollback during an incident?",
        "expected": ["Incident Commander"],
        "abstain": False
    },
    {
        "id": 5,
        "question": "Who is responsible for ingress and API contract verification?",
        "expected": ["Solution Engineer"],
        "abstain": False
    },
    {
        "id": 6,
        "question": "Who owns pool capacity and host-level constraints?",
        "expected": [],
        "abstain": True
    },
    {
        "id": 7,
        "question": "Who reviews customer communications for model rollouts?",
        "expected": [
            "Customer Success",
            "Product Manager for inference",
            "Security"
        ],
        "abstain": False
    },
    {
        "id": 8,
        "question": "Who manages infrastructure-level rollouts and emergency fallbacks?",
        "expected": ["SRE"],
        "abstain": False
    }
]


def main():
    print("Loading FAISS and embedding model once...")

    index, mapping, chunks = hr.load_faiss()
    model = hr.load_embedding_model()

    # Reuse loaded resources without modifying the original module.
    hr.load_faiss = lambda: (index, mapping, chunks)
    hr.load_embedding_model = lambda: model

    results = []

    print("\nStarting MEMORA regression tests...\n")

    for test in TESTS:
        output = io.StringIO()

        try:
            with contextlib.redirect_stdout(output):
                result = hr.hybrid_search(test["question"])

            verified = result["verified_results"]

            names = [
                item["source"]
                for item in verified
            ]

            if test["abstain"]:
                passed = len(verified) == 0
            else:
                passed = all(
                    any(
                        expected.lower() in name.lower()
                        for name in names
                    )
                    for expected in test["expected"]
                )

            status = "PASS" if passed else "FAIL"

            results.append({
                "Test": test["id"],
                "Question": test["question"],
                "Expected": "; ".join(test["expected"]) or "ABSTAIN",
                "Actual": "; ".join(names) or "ABSTAIN",
                "Status": status
            })

            print(f"Test {test['id']}: {status}")
            print(f"Question: {test['question']}")
            print(f"Actual: {', '.join(names) or 'ABSTAIN'}\n")

        except Exception as error:
            results.append({
                "Test": test["id"],
                "Question": test["question"],
                "Expected": "; ".join(test["expected"]) or "ABSTAIN",
                "Actual": str(error),
                "Status": "ERROR"
            })

            print(f"Test {test['id']}: ERROR - {error}\n")

    with open(
        "regression_test_results.csv",
        "w",
        newline="",
        encoding="utf-8"
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[
                "Test",
                "Question",
                "Expected",
                "Actual",
                "Status"
            ]
        )
        writer.writeheader()
        writer.writerows(results)

    passed = sum(
        item["Status"] == "PASS"
        for item in results
    )

    print("=" * 45)
    print(f"REGRESSION RESULT: {passed}/{len(TESTS)} PASSED")
    print("Results saved to regression_test_results.csv")
    print("=" * 45)


if __name__ == "__main__":
    main()
