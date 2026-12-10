"""Reproduce prospective NBA team form from the exact ESPN responses saved pregame."""
import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from challenger_all_sports_feature_lineage import build_lineage, read_jsonl
from challenger_prospective_pregame import name_key, team_form
from historical_outcomes import normalize_game, parse_time, scoreboard_url


def audit(events, historical, receipts, directory):
    if not isinstance(receipts, list):
        raise ValueError("missing NBA original scoreboard receipts")
    by_day, reconstructed = set(), {}
    eastern = ZoneInfo("America/New_York")
    for receipt in receipts:
        day_text = receipt["date_et"]
        day = date.fromisoformat(day_text)
        filename = day.isoformat() + ".json"
        url = scoreboard_url("nba", day)
        if (day_text != day.isoformat() or day in by_day or receipt["filename"] != filename
                or receipt["source_url"] != url):
            raise ValueError("misbound or duplicate NBA original scoreboard receipt")
        by_day.add(day)
        observed = parse_time(receipt["observed_at_utc"])
        path = Path(directory) / filename
        if path.is_symlink() or not 1 <= path.stat().st_size <= 6_000_000:
            raise ValueError("unsafe NBA original scoreboard size or path")
        raw = path.read_bytes()
        if (len(raw) != receipt["size_bytes"]
                or hashlib.sha256(raw).hexdigest() != receipt["sha256"]):
            raise ValueError("NBA original scoreboard digest mismatch")
        obj = json.loads(raw)
        if not isinstance(obj, dict) or not isinstance(obj.get("events"), list) or len(obj["events"]) >= 500:
            raise ValueError("invalid NBA original scoreboard shape")
        for event in obj["events"]:
            row = normalize_game(event, "nba", url, observed)
            if row is None or parse_time(row["event_start_utc"]).astimezone(eastern).date() != day:
                continue
            eid = row["espn_event_id"]
            if eid in reconstructed:
                raise ValueError("duplicate NBA historical game in original responses")
            reconstructed[eid] = row
    nba_history = [row for row in historical if row["league"] == "nba"]
    if (len(reconstructed) != len(nba_history) or
            any(reconstructed.get(row["espn_event_id"]) != row for row in nba_history)):
        raise ValueError("archived NBA scores do not exactly replay from original responses")
    nba_events = [row for row in events if row["league"] == "nba"]
    for row in nba_events:
        for side in ("home", "away"):
            expected = team_form(nba_history, name_key(row[side + "_team"]),
                                 parse_time(row["event_start_utc"]),
                                 parse_time(row["snapshot_completed_at_utc"]))
            if expected != row.get(side + "_team_form"):
                raise ValueError("NBA game selection and form do not reproduce")
    lineage, _ = build_lineage(nba_events, nba_history)
    both = [row for row in lineage if row["both_team_forms_reproduced"]]
    return {
        "status": ("research_prior_form_replayed" if both else "no_complete_nba_prior_form"),
        "nba_original_responses_checked": len(by_day),
        "nba_historical_score_rows_replayed": len(reconstructed),
        "nba_pregame_events_checked": len(nba_events),
        "nba_pregame_events_with_both_forms_replayed": len(both),
        "replayed_event_ids": [row["event_id"] for row in both],
        "independent_publisher_asof_authenticated": False,
        "qualified_training_rows": 0, "qualified_holdout_rows": 0,
        "champion_001_modified": False, "bet_ready": False,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--capture-dir", type=Path, required=True)
    root = p.parse_args().capture_dir
    coverage = json.loads((root / "historical_score_capture.json").read_text())
    if len(coverage["nba_original_scoreboard_receipts"]) != coverage["by_league"]["nba"]["days_ok"]:
        raise ValueError("NBA original response count does not reconcile with successful days")
    report = audit(read_jsonl(root / "prospective_event_evidence.jsonl"),
                   read_jsonl(root / "historical_published_results.jsonl"),
                   coverage["nba_original_scoreboard_receipts"],
                   root / "espn_original_nba_history")
    (root / "nba_prior_bytes_audit.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
