"""Fail-closed Challenger-001 archive handoff. No source metadata is proof of verification.

Reads candidate JSONL and writes an audit manifest without modifying Champion-001.
Rows that pass structural checks remain REVIEW, never independently certified.
"""
import argparse
import json
from collections import Counter
from pathlib import Path
from challenger_backtest import validate_record


def audit(source: Path, output: Path):
    counts = Counter()
    reasons = Counter()
    samples = []
    if not source.is_file():
        counts["missing_source"] = 1
    else:
        for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            counts["received"] += 1
            try:
                row = json.loads(line)
                validate_record(row)
                if row.get("league") != "nba" or row.get("selection_type") != "home":
                    raise ValueError("unsupported_nba_home_moneyline_market")
                counts["structurally_valid_awaiting_independent_review"] += 1
            except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
                counts["quarantined"] += 1
                reason = str(exc)[:120]
                reasons[reason] += 1
                if len(samples) < 20:
                    samples.append({"line": number, "reason": reason})
    result = {
        "mode": "challenger_001_archive_evidence_handoff",
        "source": str(source),
        "counts": dict(counts),
        "quarantine_reasons": dict(reasons),
        "quarantine_samples": samples,
        "independently_verified_training_rows": 0,
        "model_probabilities_generated": 0,
        "certified_takes": 0,
        "champion_001_modified": False,
        "status": "HOLD",
        "next_action": "Independently authenticate pregame snapshots, as-of features, settlement and source hashes before training",
        "warning": "Passing structural validation or supplying URLs does not establish independent provenance."
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default="prediction_input/nba_historical_candidates.jsonl")
    parser.add_argument("--output", default="challenger_results/nba_probability/archive_handoff_audit.json")
    args = parser.parse_args()
    print(json.dumps(audit(Path(args.source), Path(args.output)), sort_keys=True))


if __name__ == "__main__":
    main()
