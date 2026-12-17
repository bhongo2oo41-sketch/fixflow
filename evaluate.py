"""Run every message in test_messages.json through the extractor and score the results.

Usage:
    python evaluate.py                         # default model
    python evaluate.py --model claude-haiku-5-5
    python evaluate.py --limit 5               # quick check on the first 5 messages
"""

import argparse
import json
import re
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import extract as extractor
from app import triage

HERE = Path(__file__).parent


def normalize_unit(unit):
    if not unit:
        return None
    unit = re.sub(r"(?i)\b(unit|apt|apartment)\b|#", "", unit)
    return unit.replace(" ", "").upper() or None


def issue_pairs(issues):
    """A sorted list of (category, urgency) pairs, so order does not matter."""
    return sorted((i["category"], i["urgency"]) for i in issues)


def has_emergency(issues):
    return any(i["urgency"] == "emergency" for i in issues)


def score_one(expected, predicted):
    return {
        "unit_ok": normalize_unit(expected["unit"]) == normalize_unit(predicted["unit"]),
        "building_ok": expected["building"] == predicted["building"],
        "count_ok": len(expected["issues"]) == len(predicted["issues"]),
        "categories_ok": Counter(i["category"] for i in expected["issues"])
        == Counter(i["category"] for i in predicted["issues"]),
        "fully_ok": issue_pairs(expected["issues"]) == issue_pairs(predicted["issues"]),
        "expected_emergency": has_emergency(expected["issues"]),
        "predicted_emergency": has_emergency(predicted["issues"]),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=extractor.DEFAULT_MODEL)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--keyword-baseline", action="store_true",
                        help="score the no-API keyword fallback instead of Claude")
    args = parser.parse_args()

    if args.keyword_baseline:
        args.model = "keyword-fallback"
        predict = triage.keyword_triage
    else:
        predict = lambda msg: extractor.extract(msg, model=args.model).model_dump()

    cases = json.loads((HERE / "test_messages.json").read_text())[: args.limit]
    results = []
    start = time.time()

    for case in cases:
        print(f"[{case['id']:>2}/{len(cases)}] {case['message'][:60]}...")
        try:
            predicted = predict(case["message"])
            scores = score_one(case["expected"], predicted)
            error = None
        except Exception as e:  # keep going so one failure doesn't stop the run
            predicted, scores, error = None, None, str(e)
        results.append({**case, "predicted": predicted, "scores": scores, "error": error})

    scored = [r for r in results if r["scores"]]
    n = len(scored)

    def count(key):
        return sum(r["scores"][key] for r in scored)

    expected_em = [r for r in scored if r["scores"]["expected_emergency"]]
    caught = sum(r["scores"]["predicted_emergency"] for r in expected_em)
    false_alarms = sum(
        r["scores"]["predicted_emergency"] and not r["scores"]["expected_emergency"]
        for r in scored
    )

    summary = {
        "model": args.model,
        "messages": len(cases),
        "errors": len(results) - n,
        "unit_correct": f"{count('unit_ok')}/{n}",
        "building_correct": f"{count('building_ok')}/{n}",
        "issue_count_correct": f"{count('count_ok')}/{n}",
        "categories_correct": f"{count('categories_ok')}/{n}",
        "fully_correct": f"{count('fully_ok')}/{n}",
        "emergencies_caught": f"{caught}/{len(expected_em)}",
        "false_alarms": false_alarms,
        "seconds": round(time.time() - start, 1),
    }

    print("\n" + "=" * 50)
    print(f" RESULTS  ({args.model})")
    print("=" * 50)
    for key, value in summary.items():
        if key != "model":
            print(f" {key.replace('_', ' '):<22} {value}")

    misses = [r for r in results if r["error"] or not r["scores"]["fully_ok"]]
    if misses:
        print("\n MISTAKES TO LOOK AT")
        print("-" * 50)
        for r in misses:
            print(f" #{r['id']} ({r['note']})")
            if r["error"]:
                print(f"    error: {r['error']}")
                continue
            print(f"    expected:  unit={r['expected']['unit']} building={r['expected']['building']} "
                  f"issues={issue_pairs(r['expected']['issues'])}")
            print(f"    predicted: unit={r['predicted']['unit']} building={r['predicted']['building']} "
                  f"issues={issue_pairs(r['predicted']['issues'])}")

    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    out_file = out_dir / f"run_{datetime.now():%Y%m%d_%H%M%S}.json"
    out_file.write_text(json.dumps({"summary": summary, "results": results}, indent=2))
    print(f"\nSaved full results to {out_file}")


if __name__ == "__main__":
    main()
