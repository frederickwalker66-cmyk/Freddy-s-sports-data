"""Capture original same-day ESPN NBA schedule for injury-source linkage only.

Uses actual receive time, exact existing schedule parser, and original bytes.
No odds provider, probability, roster clearance, training or certification.
"""
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import argparse
import hashlib
import json
from independent_schedule_review import download_json_original, _parse_schedule_response

ET = ZoneInfo("America/New_York")


def clock():
    return datetime.now(timezone.utc)


def capture(output_dir, fetch=download_json_original, now=clock):
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=False)
    started = now()
    if started.tzinfo is None:
        raise ValueError("missing_capture_clock_timezone")
    date = started.astimezone(ET).date().isoformat()
    url = ("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/"
           "scoreboard?dates=" + date.replace("-", "") + "&limit=100")
    records, original_sha, error = [], None, None
    try:
        payload, raw = fetch(url)
        observed = now()
        if (observed.tzinfo is None or observed < started or
                observed.astimezone(ET).date().isoformat() != date):
            raise ValueError("invalid_schedule_observation_clock")
        if not isinstance(raw, bytes) or not 1 <= len(raw) <= 5_000_000:
            raise ValueError("invalid_schedule_bytes")
        if json.loads(raw) != payload:
            raise ValueError("schedule_payload_does_not_match_original_bytes")
        events, _ = _parse_schedule_response(payload, "nba", url, date, observed)
        original_sha = hashlib.sha256(raw).hexdigest()
        (root / "espn_nba_schedule_original.json").write_bytes(raw)
        records = [
            {"record_type": "prospective_evidence_snapshot_research_only",
             "league": "nba", "espn_schedule_event_id": e["provider_game_id"],
             "home_team": e["home_team"], "away_team": e["away_team"],
             "event_start_utc": e["start_utc"],
             "snapshot_completed_at_utc": observed.isoformat(),
             "schedule_source_url": url,
             "espn_original_schedule_sha256_research_only": original_sha,
             "player_level_status_parsed_and_verified": False,
             "qualified_for_challenger_backtest": False,
             "certified_prediction": False, "model_probability": None,
             "bet_ready": False, "champion_001_modified": False}
            for e in events
        ]
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        error = type(exc).__name__
        observed = now()
    (root / "events.jsonl").write_text("".join(
        json.dumps(e, sort_keys=True) + "\n" for e in records), encoding="utf8")
    report = {"status": "source_captured_research_only" if error is None else
              "HOLD_schedule_source_unavailable", "observed_at_utc": observed.isoformat(),
              "schedule_source_url": url, "original_sha256": original_sha,
              "future_events": len(records), "source_error": error,
              "verified_draftkings_checkout_prices": 0, "certified_picks": 0,
              "champion_001_modified": False}
    (root / "schedule_capture_report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf8")
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output-dir", required=True)
    print(json.dumps(capture(p.parse_args().output_dir), sort_keys=True))
