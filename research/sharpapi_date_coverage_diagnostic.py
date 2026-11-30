"""Fail-closed date and market coverage diagnostic for V8/SharpAPI research.

Counts *unique games*, not duplicated quote rows. Never certifies a price.
"""
import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


def utc(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else None
    except ValueError:
        return None


def read_jsonl(path):
    with open(path, encoding="utf-8") as source:
        for line in source:
            if line.strip():
                yield json.loads(line)


def diagnose(forecasts, observations):
    forecast_games = set()
    odds_games = set()
    qualifying_odds_games = set()
    forecast_dates = Counter()
    odds_dates = Counter()
    rejected = Counter()
    for row in forecasts:
        tip = utc(row.get("original_tipoff_utc"))
        created = utc(row.get("original_forecast_utc"))
        if not tip or not created or created >= tip:
            rejected["forecast_missing_or_nonpregame_timestamp"] += 1
            continue
        game = (row.get("original_home_team"), row.get("original_away_team"), tip.isoformat())
        forecast_games.add(game)
        forecast_dates[tip.date().isoformat()] += 1
    nba_observations = 0
    for row in observations:
        if row.get("league") != "nba":
            continue
        nba_observations += 1
        tip = utc(row.get("event_start_time"))
        observed = utc(row.get("timestamp"))
        if not tip:
            rejected["odds_invalid_tipoff"] += 1
            continue
        game = (row.get("home_team"), row.get("away_team"), tip.isoformat())
        odds_games.add(game)
        odds_dates[tip.date().isoformat()] += 1
        if row.get("market_type") != "moneyline":
            rejected["odds_not_moneyline"] += 1
        elif str(row.get("sportsbook", "")).lower() != "draftkings":
            rejected["odds_not_draftkings"] += 1
        elif row.get("is_player_prop") or row.get("is_alternate_line"):
            rejected["odds_prop_or_alternate"] += 1
        elif not observed or observed >= tip:
            rejected["odds_missing_or_nonpregame_timestamp"] += 1
        else:
            qualifying_odds_games.add(game)
    forecast_days = {g[2][:10] for g in forecast_games}
    odds_days = {g[2][:10] for g in odds_games}
    return {
        "classification": "RESEARCH_COVERAGE_DIAGNOSTIC_ONLY",
        "forecast_unique_games": len(forecast_games),
        "nba_odds_observation_rows": nba_observations,
        "nba_odds_unique_games": len(odds_games),
        "nba_qualifying_moneyline_unique_games": len(qualifying_odds_games),
        "forecast_game_dates_utc": sorted(forecast_days),
        "odds_game_dates_utc": sorted(odds_days),
        "overlapping_game_dates_utc": sorted(forecast_days & odds_days),
        "exact_team_tipoff_overlap_games": len(forecast_games & odds_games),
        "qualifying_moneyline_overlap_games": len(forecast_games & qualifying_odds_games),
        "rejected_row_reasons": dict(sorted(rejected.items())),
        "forecast_rows_by_game_date_utc": dict(sorted(forecast_dates.items())),
        "nba_odds_rows_by_game_date_utc": dict(sorted(odds_dates.items())),
        "verified_executable_prices": 0,
        "certified_bets": 0,
        "champion_001_modified": False,
        "decision": "HOLD",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--forecasts", required=True)
    parser.add_argument("--odds", required=True, nargs="+")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    report = diagnose(list(read_jsonl(args.forecasts)),
                      [row for path in args.odds for row in read_jsonl(path)])
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items()
                      if not k.endswith("_by_game_date_utc")}, sort_keys=True))


if __name__ == "__main__":
    main()
