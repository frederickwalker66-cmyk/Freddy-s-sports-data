"""Read-only Challenger-001 qualification gap summary. Never promotes evidence."""
import argparse
from collections import Counter
import json
from pathlib import Path

REQUIREMENTS = (
    "published_score_second_source_agreement",
    "independent_original_pregame_feature_publication",
    "independently_authenticated_original_capture_receipt",
    "independent_outcome_adjudication",
    "bookmaker_market_settlement_reconciliation",
)

def summarize(rows):
    status = Counter()
    missing = Counter()
    ids = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("qualification row must be an object")
        event = row.get("event_id")
        if not isinstance(event, str) or not event.isdigit() or event in ids:
            raise ValueError("missing or duplicate NBA event id")
        ids.add(event)
        if row.get("independent_qualification") is not False or row.get("bet_ready") is not False:
            raise ValueError("unexpected promoted evidence: fail closed")
        state = row.get("qualification_status")
        if state not in ("HOLD", "FAIL"):
            raise ValueError("unexpected qualification status")
        status[state] += 1
        evidence = row.get("evidence")
        if not isinstance(evidence, dict) or set(evidence) != set(REQUIREMENTS):
            raise ValueError("unexpected evidence schema")
        if any(type(v) is not bool for v in evidence.values()):
            raise ValueError("non-boolean evidence state")
        expected = {k for k, v in evidence.items() if not v}
        if set(row.get("missing", [])) != expected:
            raise ValueError("inconsistent missing-evidence report")
        missing.update(expected)
    return {
        "stage": "challenger_001_independent_evidence_gap_audit",
        "candidate_games": len(ids),
        "status_counts": dict(status),
        "missing_by_requirement": {k: missing[k] for k in REQUIREMENTS},
        "independently_qualified_games": 0,
        "minimum_training_games": 200,
        "minimum_later_holdout_games": 50,
        "training_authorized": False,
        "champion_001_modified": False,
        "warning": "A review inventory is not independent authentication or training evidence.",
    }

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.review.read_text(encoding="utf-8").splitlines() if line.strip()]
    report = summarize(rows)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, sort_keys=True))

if __name__ == "__main__":
    main()
