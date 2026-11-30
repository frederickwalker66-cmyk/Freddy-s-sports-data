"""Require independently collected ESPN schedule mapping for SharpAPI candidates.

Consumes output of challenger_schedule_crosswalk.build_manifest and the
read-only SharpAPI candidate report. Never authenticates sportsbook checkout
prices, Champion-001, EV, CLV, ROI or a wager.
"""
import argparse
import json
from pathlib import Path


def verify_candidates(candidate_report, schedule_manifest):
    manifest = {}
    duplicates = set()
    for e in schedule_manifest.get("events", []):
        if e.get("league") != "nba":
            continue
        key = str(e.get("event_id", ""))
        if not key or not str(e.get("espn_event_id", "")).isdigit():
            continue
        if key in manifest:
            duplicates.add(key)
        else:
            manifest[key] = e
    results = []
    for candidate in candidate_report.get("matches", []):
        row = dict(candidate)
        provider = str(row.get("provider_event_id", ""))
        evidence = manifest.get(provider) if provider not in duplicates else None
        verified = bool(
            evidence
            and str(evidence["espn_event_id"]) == str(row.get("espn_event_id"))
            and evidence.get("home_team") == row.get("home_team")
            and evidence.get("away_team") == row.get("away_team")
            and evidence.get("start_utc", "").replace("Z", "+00:00")
                == row.get("tipoff_utc")
            and evidence.get("source_url", "").startswith("https://site.api.espn.com/")
            and evidence.get("espn_observed_at_utc")
        )
        row["event_identity_independently_verified"] = verified
        row["espn_schedule_source_url"] = evidence.get("source_url") if verified else None
        row["espn_schedule_observed_at_utc"] = evidence.get("espn_observed_at_utc") if verified else None
        row["sportsbook_price_executable_verified"] = False
        row["research_roi_eligible"] = False
        row["certified_ev_eligible"] = False
        row["decision"] = ("HOLD_PRICE_NOT_EXECUTABLE_VERIFIED" if verified
                           else "HOLD_UNVERIFIED_EVENT_CROSSWALK_AND_PRICE")
        results.append(row)
    return {
        "classification": "RESEARCH_ONLY_HOLD",
        "candidate_rows": len(results),
        "schedule_corroborated_rows": sum(r["event_identity_independently_verified"] for r in results),
        "verified_executable_prices": 0,
        "certified_bets": 0,
        "matches": results,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--candidates", required=True)
    p.add_argument("--schedule-manifest", required=True)
    p.add_argument("--output", required=True)
    a = p.parse_args()
    report = verify_candidates(json.loads(Path(a.candidates).read_text()),
                               json.loads(Path(a.schedule_manifest).read_text()))
    Path(a.output).parent.mkdir(parents=True, exist_ok=True)
    Path(a.output).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "matches"}))


if __name__ == "__main__":
    main()
