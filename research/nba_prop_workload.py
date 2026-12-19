"""Pregame exclusion checks shared by NBA rankings and ticket review.

The trusted caller supplies V8 player forms keyed by (event_id, person_id)
after checking the provider identity crosswalk and source records. Never read
this mapping from the selection itself. These checks can veto, never certify.
"""
from datetime import timedelta
from math import isfinite

from challenger_market_probability import player_readiness_review
from challenger_prospective_outcome_validation import instant
from v8_nba_player_recent_form import LAG_HOURS


def workload_blockers(row, verified_player_forms, *, now):
    """Compare the reviewed low-minutes scenario with five mature appearances."""
    try:
        readiness = player_readiness_review(dict(row, market="player_prop"), now=now)
        if readiness["blockers"]:
            return readiness["blockers"]
        evidence = row["player_readiness_evidence"]
        if evidence.get("foul_risk_reviewed") is not True:
            return ["nba_foul_risk_not_reviewed"]
        key = (row["event_id"], row["person_id"])
        form = (verified_player_forms or {}).get(key)
        if not isinstance(form, dict):
            return ["nba_verified_workload_history_missing"]
        event, player, team = (row.get(k) for k in
                               ("espn_event_id", "espn_player_id", "espn_team_id"))
        if (not all(isinstance(x, str) and x.isdecimal() for x in (event, player, team))
                or form["scheduled_event_id"] != event
                or form["historical_espn_player_id"] != player
                or instant(form["scheduled_start_utc"]) != instant(row["start_utc"])):
            return ["nba_workload_identity_mismatch"]
        snap = instant(row["snapshot_utc"])
        as_of = instant(form["forecast_as_of_utc"])
        if not snap - timedelta(hours=24) <= as_of <= snap:
            return ["nba_workload_stale_or_future"]
        window = form["player_last5"]
        games = window["workload"]
        ids = window["source_game_event_ids"]
        if (window["full_window"] is not True or len(games) != 5
                or len(set(ids)) != 5 or event in ids
                or [g["event_id"] for g in games] != ids):
            return ["nba_workload_incomplete_or_duplicate_history"]

        short = 0
        foul_short = False
        for game in games:
            minutes, fouls = game["minutes"], game["personal_fouls"]
            if (game["team_id"] != team or type(minutes) not in (int, float)
                    or not isfinite(minutes) or not 0 < minutes <= 70
                    or type(fouls) is not int or not 0 <= fouls <= 6
                    or instant(game["start_utc"]) + timedelta(hours=LAG_HOURS) > as_of):
                return ["nba_workload_unusable_appearance"]
            if minutes < evidence["minutes_low"]:
                short += 1
                foul_short |= fouls >= 5

        # Conservative review triggers, not fitted probabilities or claims
        # that foul trouble caused a substitution.
        reasons = []
        if short >= 2:
            reasons.append("nba_repeated_minutes_below_reviewed_low")
        if foul_short:
            reasons.append("nba_high_foul_game_below_reviewed_low")
        return reasons
    except (KeyError, ValueError, TypeError, OverflowError, AttributeError):
        return ["nba_invalid_workload_evidence"]
