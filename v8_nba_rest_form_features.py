"""Point-in-time NBA rest and rolling team-form features (V8 research only).

The latest *observed* prior game supplies the calendar rest/B2B flag, while
published scores enter last-5/last-10 form only after the existing conservative
48-hour maturity embargo. No result from the target game, future score, betting
odds, inferred roster or Champion-001 probability enters this feature stream.
These are candidate Challenger training inputs, not calibrated betting edges.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from statistics import mean
from zoneinfo import ZoneInfo

from challenger_elo_walkforward import validate_game
from challenger_research_features import validated as validate_source_record
from historical_outcomes import parse_time, scoreboard_url

NY = ZoneInfo("America/New_York")
MATURITY_HOURS = 48
FEATURE_VERSION = "nba-rest-b2b-last5-last10-research-v1"
OPPONENT_MARGIN_VERSION = "nba-opponent-margin-research-v1"
OPPONENT_WINDOW = 5


def _window(eligible, n):
    """Return all available matured rows, never pad a missing window with wins."""
    rows = eligible[-n:]
    return {
        "requested_games": n,
        "available_matured_games": len(rows),
        "complete_window": len(rows) == n,
        "win_rate": round(mean(r["won"] for r in rows), 6) if rows else None,
        "average_point_margin": round(mean(r["margin"] for r in rows), 4) if rows else None,
        "average_points_scored": round(mean(r["scored"] for r in rows), 4) if rows else None,
        "average_points_allowed": round(mean(r["allowed"] for r in rows), 4) if rows else None,
        "source_espn_event_ids": [r["event_id"] for r in rows],
    }


def _opponent_adjusted_window(rows, team_games, n):
    """Descriptive strength adjustment, not a forecast of spread coverage.

    Opponent strength is its mean margin in five games matured before the
    historical matchup, excluding the matchup itself. This is reconstructed
    from results observed by the current target forecast, not proof of original
    historical publication times. No missing opponent sample is imputed.
    """
    window = rows[-n:]
    adjusted, evidence = [], []
    for row in window:
        opponent_history = sorted(
            (r for r in team_games[row["opponent_id"]]
             if r["started"] + timedelta(hours=MATURITY_HOURS) <= row["started"]
             and r["event_id"] != row["event_id"]),
            key=lambda r: (r["started"], r["event_id"]))[-OPPONENT_WINDOW:]
        if len(opponent_history) != OPPONENT_WINDOW:
            continue
        strength = mean(r["margin"] for r in opponent_history)
        adjusted.append(row["margin"] + strength)
        evidence.append({"event_id": row["event_id"],
                         "opponent_prior_event_ids": [r["event_id"] for r in opponent_history]})
    complete = len(window) == n and len(adjusted) == n
    return {"requested_games": n, "available_adjusted_games": len(adjusted),
            "complete_window": complete,
            "average_opponent_adjusted_margin": round(mean(adjusted), 4) if complete else None,
            "source_events": evidence}


def _team_features(entries, target_start, capture_at, team_games):
    target_day = target_start.astimezone(NY).date()
    past = [r for r in entries if r["started"] < target_start
            and r["started"] < capture_at and r["retrieved"] <= capture_at]
    past.sort(key=lambda r: (r["started"], r["event_id"]))
    last = past[-1] if past else None
    if last:
        dates_apart = (target_day - last["started"].astimezone(NY).date()).days
        if dates_apart < 0:
            raise ValueError("NBA_prior_game_calendar_order_invalid")
        rest_days = max(0, dates_apart - 1)
        b2b = dates_apart == 1
    else:
        dates_apart, rest_days, b2b = None, None, None
    # Observing yesterday's FINAL does not authorize using yesterday's score
    # in a forecast: the 48h embargo is applied independently.
    matured = [r for r in past
               if r["started"] + timedelta(hours=MATURITY_HOURS) <= capture_at]
    return {
        "previous_game_date_et": (
            last["started"].astimezone(NY).date().isoformat() if last else None),
        "days_between_game_dates": dates_apart,
        "rest_days": rest_days,
        "back_to_back_second_night": b2b,
        "prior_game_event_id_for_rest_only": last["event_id"] if last else None,
        "last5": _window(matured, 5),
        "last10": _window(matured, 10),
        "opponent_adjusted_last5": _opponent_adjusted_window(matured, team_games, 5),
        "opponent_adjusted_last10": _opponent_adjusted_window(matured, team_games, 10),
    }


def build_features(history, schedule, captured_at):
    """Compute per-game home/away context from independently timestamped history.

    Every historical row must be original-source-shaped, captured before the
    forecast and associated with its published Eastern-date scoreboard URL.
    Never impute an absent previous game or extend earlier-season statistics.
    """
    asof = parse_time(captured_at.isoformat() if hasattr(captured_at, "isoformat")
                      else captured_at)
    if not isinstance(history, list) or not isinstance(schedule, list):
        raise ValueError("NBA_history_and_schedule_lists_required")
    team_games = defaultdict(list)
    seen = set()
    for row in history:
        validate_source_record(row)
        league, started, event_id, home, away, result = validate_game(row)
        if league != "nba" or result not in (0, 1):
            raise ValueError("NBA_only_binary_regular_season_history")
        if row.get("source_url") != scoreboard_url(
                "nba", started.astimezone(NY).date()):
            raise ValueError("historical_NBA_source_date_mismatch")
        retrieved = parse_time(row["retrieved_at_utc"])
        if not started < retrieved <= asof:
            raise ValueError("NBA_historical_result_not_observed_by_forecast")
        if event_id in seen:
            raise ValueError("duplicate_NBA_history_event")
        seen.add(event_id)
        for tid, scored, allowed in (
                (home, row["home_score"], row["away_score"]),
                (away, row["away_score"], row["home_score"])):
            team_games[tid].append({
                "started": started, "retrieved": retrieved,
                "event_id": event_id, "won": int(scored > allowed),
                "margin": scored - allowed, "scored": scored, "allowed": allowed,
                "opponent_id": away if tid == home else home,
            })
    output = {}
    for game in schedule:
        if not isinstance(game, dict) or game.get("league") != "nba":
            raise ValueError("NBA_future_schedule_required")
        game_id = game.get("espn_event_id")
        home, away = game.get("home_team_espn_id"), game.get("away_team_espn_id")
        if game_id in output:
            raise ValueError("duplicate_future_NBA_identity")
        if (not isinstance(game_id, str) or not game_id
                or not isinstance(home, str) or not isinstance(away, str)
                or home == away):
            raise ValueError("invalid_NBA_future_identity")
        start = parse_time(game["start_utc"])
        if start <= asof:
            continue
        output[game_id] = {
            "feature_version": FEATURE_VERSION,
            "score_maturity_embargo_hours": MATURITY_HOURS,
            "last_game_date_uses_observed_prior_event_only": True,
            "full_5_and_10_game_windows_required_for_complete_form": True,
            "home": _team_features(team_games[home], start, asof, team_games),
            "away": _team_features(team_games[away], start, asof, team_games),
            "opponent_adjusted_margin_version": OPPONENT_MARGIN_VERSION,
            "opponent_adjusted_margin_is_reconstructed_context_only": True,
            "opponent_adjusted_margin_applied_to_spread_probability": False,
            "derived_as_of_utc": asof.isoformat(),
            "champion_001_modified": False,
            "applied_as_probability_weight": False,
        }
    return output
