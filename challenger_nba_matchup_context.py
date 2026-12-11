"""Point-in-time NBA schedule, defense and positional context, research only.

Inputs are source-review attestations, not proof of independent authentication.
No odds, betting splits, fixed betting boosts or postgame target data.
"""
from datetime import timedelta
from zoneinfo import ZoneInfo
import math
import re

from challenger_prospective_outcome_validation import instant

VERSION = "nba_rest_defense_position_v1"
ET = ZoneInfo("America/New_York")
POSITIONS = ("PG", "SG", "SF", "PF", "C")
PLAYER_MARKETS = ("player_prop", "player_combo")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def number(value, low, high):
    require(type(value) in (int, float) and math.isfinite(value)
            and low <= value <= high, "invalid matchup numeric value")
    return value


def evidence(block, snapshot):
    require(isinstance(block, dict), "missing matchup evidence")
    require(isinstance(block.get("source_sha256"), str)
            and re.fullmatch(r"[0-9a-f]{64}", block["source_sha256"]),
            "missing matchup source digest")
    captured = instant(block.get("as_of_utc"))
    require(captured <= snapshot, "future matchup evidence")
    return captured


def team_context(block, team_id, snapshot, start, event_id):
    captured = evidence(block, snapshot)
    require(block.get("team_id") == team_id and block.get("schedule_complete") is True,
            "unverified schedule identity or coverage")
    # Require complete recent schedule coverage; no missing-game-as-rest default.
    coverage = instant(block.get("coverage_start_utc"))
    require(coverage <= start - timedelta(days=14), "incomplete rest history")
    require(start - timedelta(hours=24) <= captured <= snapshot,
            "stale schedule or defense snapshot")
    games = block.get("prior_games")
    require(isinstance(games, list) and 0 < len(games) <= 40,
            "missing or oversized prior game history")
    tips, ids = [], set()
    for game in games:
        require(isinstance(game, dict), "invalid prior game")
        key = game.get("event_id")
        tip, final = instant(game.get("start_utc")), instant(game.get("final_observed_utc"))
        require(isinstance(key, str) and key and key != event_id and key not in ids,
                "duplicate or target game in rest history")
        require(game.get("team_id") == team_id and game.get("status") == "final"
                and coverage <= tip < final <= captured and tip < start,
                "invalid prior game identity or timing")
        tips.append(tip)
        ids.add(key)
    prior = max(tips)
    require(prior >= start - timedelta(days=30), "no sufficiently recent prior game")
    day = start.astimezone(ET).date()
    previous_day = prior.astimezone(ET).date()
    require(previous_day < day, "same-day prior tip unsupported")
    gaps = (day - previous_day).days
    recent = sum(1 for tip in tips if 1 <= (day - tip.astimezone(ET).date()).days <= 3)
    require(type(block.get("defense_sample_games")) is int
            and block["defense_sample_games"] >= 5, "small defensive sample")
    return {
        "rest_days": gaps - 1,
        "hours_since_tip": (start - prior).total_seconds() / 3600,
        "back_to_back": int(gaps == 1),
        "three_in_four": int(recent >= 2),
        "def_rating": number(block.get("defensive_rating_per_100"), 40, 200),
    }


def derive_matchup_features(row, *, market):
    """Use identical feature derivation in retrospective training and live scoring."""
    require(row.get("context_version") == VERSION, "unsupported matchup schema")
    context = row.get("matchup_context")
    snapshot, start = instant(row.get("snapshot_utc")), instant(row.get("start_utc"))
    require(snapshot < start, "not a pregame matchup")
    event_id = row.get("event_id")
    team, opp = row.get("team_id"), row.get("opponent_team_id")
    require(all(isinstance(x, str) and x for x in (event_id, team, opp))
            and team != opp, "missing matchup identity")
    require(isinstance(context, dict) and context.get("event_id") == event_id,
            "matchup event mismatch")
    if market == "moneyline":
        require(team == row.get("home_team_id") and opp == row.get("away_team_id"),
                "moneyline context must be home oriented")
    else:
        require(context.get("contract") == row.get("contract"),
                "matchup contract mismatch")
    a = team_context(context.get("team"), team, snapshot, start, event_id)
    b = team_context(context.get("opponent"), opp, snapshot, start, event_id)
    out = {
        "ctx_team_rest_days": a["rest_days"],
        "ctx_opponent_rest_days": b["rest_days"],
        "ctx_rest_advantage_days": a["rest_days"] - b["rest_days"],
        "ctx_hours_since_tip_advantage": a["hours_since_tip"] - b["hours_since_tip"],
        "ctx_team_back_to_back": a["back_to_back"],
        "ctx_opponent_back_to_back": b["back_to_back"],
        "ctx_team_three_in_four": a["three_in_four"],
        "ctx_opponent_three_in_four": b["three_in_four"],
        "ctx_team_def_rating": a["def_rating"],
        "ctx_opponent_def_rating": b["def_rating"],
    }
    if market in PLAYER_MARKETS:
        p = context.get("position_defense")
        captured = evidence(p, snapshot)
        position = p.get("position")
        require(isinstance(row.get("person_id"), str) and row["person_id"]
                and p.get("person_id") == row["person_id"] and p.get("team_id") == team
                and p.get("opponent_team_id") == opp and position in POSITIONS
                and p.get("contract") == row.get("contract")
                and p.get("roster_position_reviewed") is True,
                "player roster, position or contract mismatch")
        require(start - timedelta(hours=24) <= captured, "stale position defense")
        require(p.get("unit") == "stat_per_100_possessions"
                and type(p.get("sample_games")) is int and p["sample_games"] >= 5,
                "missing comparable positional defense sample")
        rate = number(p.get("opponent_allowed"), 0, 300)
        league_rate = number(p.get("league_allowed"), 0.01, 300)
        out["ctx_positional_allowed_ratio"] = rate / league_rate
        out["ctx_position_sample_games"] = number(p["sample_games"], 5, 10000)
        out.update({"ctx_position_" + pos: int(pos == position) for pos in POSITIONS})
    return out
