"""Fail-closed DraftKings-labeled live-reference board from existing SportsGameOdds captures.
No provider requests, native probabilities, executable checkout claims, or wagering.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from v8_sgo_research import audit_source_archive

def build(directory, now=None):
    report = audit_source_archive(directory, now=now)
    rows = []
    for item in report["recent_upcoming_quote_references"]:
        rows.append({
            "league": item["league"],
            "matchup": item["matchup"],
            "market": item["market"],
            "selection": item["selection"],
            "line": item["line"],
            "draftkings_labeled_american_odds": item["provider_american_odds"],
            "quote_timestamp_utc": item["source_quote_utc"],
            "captured_timestamp_utc": item["captured_utc"],
            "provider": "SportsGameOdds v2",
            "sportsbook_label": "DraftKings",
            "quote_kind": "THIRD_PARTY_REFERENCE_NOT_EXECUTABLE_CHECKOUT",
            "opening_line": None,
            "line_movement": None,
            "reverse_line_movement": "UNVERIFIED",
            "native_probability": None,
            "expected_value": None,
            "decision": "HOLD",
        })
    return {
        "report_type": "FREDDYS_DRAFTKINGS_LIVE_REFERENCE_BOARD",
        "generated_utc": (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(),
        "status": "FRESH_PROVIDER_REFERENCES_HOLD" if rows else "NO_FRESH_DRAFTKINGS_REFERENCES_HOLD",
        "freshness_seconds_max": 120,
        "source": "SportsGameOdds v2 DraftKings-labeled pregame quotes",
        "draftkings_checkout_verified": False,
        "live_lines": rows,
        "line_movement_verified": False,
        "certified_take_count": 0,
        "champion_001_modified": False,
        "note": "Odds may change; verify current price and availability directly at DraftKings before wagering."
    }

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshots", default="snapshots")
    parser.add_argument("--output", default="validation_sgo/draftkings_live_reference_board.json")
    args = parser.parse_args()
    result = build(args.snapshots)
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "fresh_quotes": len(result["live_lines"]), "certified_take_count": 0}))
if __name__ == "__main__":
    main()
