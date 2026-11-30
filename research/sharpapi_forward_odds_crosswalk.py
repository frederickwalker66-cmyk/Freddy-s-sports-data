"""Fail-closed, research-only NBA forecast/SharpAPI odds crosswalk.

Input: durable FORECAST_HISTORY.jsonl and original sharpapi_dk_*.jsonl.
No API calls, model mutation, ROI, EV, certification, or betting decisions.
A team/date match is a CANDIDATE, not independently verified event identity.
"""
import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


def clock(value):
    if not isinstance(value, str):
        return None
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return d.astimezone(timezone.utc) if d.tzinfo else None
    except ValueError:
        return None


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def crosswalk(forecasts, odds):
    by_game = {}
    for f in forecasts:
        tip = clock(f.get("original_tipoff_utc"))
        forecast_time = clock(f.get("original_forecast_utc"))
        if not tip or not forecast_time or forecast_time >= tip:
            continue
        key = (f.get("original_home_team"), f.get("original_away_team"), tip.date())
        by_game.setdefault(key, []).append(f)
    results = []
    for q in odds:
        if q.get("league") != "nba" or q.get("market_type") != "moneyline":
            continue
        if q.get("sportsbook", "").lower() != "draftkings":
            continue
        if q.get("is_player_prop") or q.get("is_alternate_line"):
            continue
        tip, observed = clock(q.get("event_start_time")), clock(q.get("timestamp"))
        if not tip or not observed or observed >= tip:
            continue
        key = (q.get("home_team"), q.get("away_team"), tip.date())
        for f in by_game.get(key, []):
            original_tip = clock(f["original_tipoff_utc"])
            forecast_time = clock(f["original_forecast_utc"])
            if original_tip != tip:
                continue
            selection = q.get("selection")
            if selection not in (f["original_home_team"], f["original_away_team"]):
                continue
            # A price observed before the forecast cannot establish an executable
            # quote at forecast time. Retain it as context, never as a trade.
            timing = "AFTER_FORECAST" if observed >= forecast_time else "BEFORE_FORECAST"
            results.append({
                "espn_event_id": f.get("espn_event_id"),
                "provider_event_id": q.get("event_id"),
                "home_team": key[0], "away_team": key[1],
                "tipoff_utc": tip.isoformat(),
                "forecast_utc": forecast_time.isoformat(),
                "quote_utc": observed.isoformat(),
                "quote_timing": timing,
                "selection": selection,
                "odds_american": q.get("odds_american"),
                "grade_status": f.get("grade_status"),
                "original_model_home_win_probability": f.get("original_model_home_win_probability"),
                "source": q.get("source"),
                "sportsbook": q.get("sportsbook"),
                "event_identity_independently_verified": False,
                "sportsbook_price_executable_verified": False,
                "research_roi_eligible": False,
                "certified_ev_eligible": False,
                "decision": "HOLD_UNVERIFIED_EVENT_CROSSWALK_AND_PRICE",
            })
    return results


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--forecasts", required=True)
    p.add_argument("--odds", required=True, nargs="+")
    p.add_argument("--output", required=True)
    args = p.parse_args()
    forecasts = list(read_jsonl(args.forecasts))
    quotes = [q for path in args.odds for q in read_jsonl(path)]
    matches = crosswalk(forecasts, quotes)
    report = {
        "classification": "RESEARCH_ONLY_HOLD",
        "forecast_records": len(forecasts),
        "odds_observations": len(quotes),
        "candidate_quote_rows": len(matches),
        "candidate_games": len(set(r["espn_event_id"] for r in matches)),
        "graded_candidate_games": len(set(r["espn_event_id"] for r in matches
            if str(r["grade_status"]).startswith("GRADED"))),
        "verified_crosswalk_games": 0,
        "verified_executable_prices": 0,
        "certified_ev_bets": 0,
        "matches": matches,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "matches"}, sort_keys=True))


if __name__ == "__main__":
    main()
