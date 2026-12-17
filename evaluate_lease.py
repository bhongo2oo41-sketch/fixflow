"""Score lease retrieval on lease_questions.json. Runs offline (no API key needed).

    python evaluate_lease.py

Retrieval is what this measures: did the search find the right clause, and did it
refuse questions the lease doesn't answer. Answer wording with Claude is a separate
check, run with an API key later.
"""

import json
from pathlib import Path

from app import lease

HERE = Path(__file__).parent


def main():
    index = lease.get_index()
    questions = json.loads((HERE / "lease_questions.json").read_text())

    answerable = [q for q in questions if q["expected_clause"]]
    unanswerable = [q for q in questions if not q["expected_clause"]]
    top1 = top3 = refused = 0
    misses = []

    for q in questions:
        hits = index.search(q["question"], k=3)
        ranked = [clause["clause_id"] for clause, _ in hits]
        predicted = ranked[0] if hits and hits[0][1] >= lease.MIN_SCORE else None

        if q["expected_clause"]:
            top1 += predicted == q["expected_clause"]
            top3 += q["expected_clause"] in ranked[:3] and predicted is not None
            if predicted != q["expected_clause"]:
                misses.append((q["question"], q["expected_clause"], predicted, ranked))
        else:
            refused += predicted is None
            if predicted is not None:
                misses.append((q["question"], None, predicted, ranked))

    print("=" * 56)
    print(" LEASE RETRIEVAL RESULTS (keyword BM25, min score %.1f)" % lease.MIN_SCORE)
    print("=" * 56)
    print(f" clauses indexed           {len(index.clauses)}")
    print(f" top-1 clause correct      {top1}/{len(answerable)}")
    print(f" expected clause in top 3  {top3}/{len(answerable)}")
    print(f" refused (not in lease)    {refused}/{len(unanswerable)}")

    if misses:
        print("\n MISSES")
        print("-" * 56)
        for question, expected, predicted, ranked in misses:
            print(f" Q: {question}")
            print(f"    expected {expected}, got {predicted}, ranking {ranked}")


if __name__ == "__main__":
    main()
