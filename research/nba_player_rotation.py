"""NBA lineup context for Challenger research, not source authentication."""
from datetime import timedelta
import re

from challenger_prospective_outcome_validation import instant
from challenger_nba_matchup_context import POSITIONS

VERSION = "nba_reviewed_rotation_v1"
ACTIVE = {"starter", "bench"}


def valid_digest(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _snapshot(block, team):
    if (not isinstance(block, dict) or block.get("team_id") != team
            or not valid_digest(block.get("source_sha256"))
            or block.get("rotation_coverage_reviewed") is not True):
        raise ValueError("rotation identity or review missing")
    entries = block.get("rotation")
    if not isinstance(entries, list) or not 5 <= len(entries) <= 20:
        raise ValueError("rotation list missing or out of bounds")
    roles = {}
    for person in entries:
        key, role = person["person_id"], person["role"]
        if (not isinstance(key, str) or not key or key in roles
                or role not in ("starter", "bench", "out")):
            raise ValueError("ambiguous rotation identity or role")
        roles[key] = role
    if sum(role == "starter" for role in roles.values()) != 5:
        raise ValueError("five reviewed starters required")
    return roles


def player_rotation_review(candidate, readiness, *, now):
    """Bind the minutes/rate review to the latest reviewed lineup packet.

    The older lineup is from a previous game for the same team. Absences and
    role changes are descriptive evidence, not a fixed usage or minutes boost.
    """
    def hold(code):
        return {"status": "HOLD", "blocker": code, "independent_authentication": False}

    if candidate.get("league") != "nba" or candidate.get("market") not in ("player_prop", "player_combo"):
        return {"status": "NOT_APPLICABLE"}
    if readiness.get("status") != "REVIEW_ATTESTED_ONLY":
        return hold("player_readiness_not_reviewed")
    data = candidate.get("nba_rotation_evidence")
    if not isinstance(data, dict) or data.get("version") != VERSION:
        return hold("missing_versioned_nba_rotation_evidence")
    try:
        event, team, person = (candidate[k] for k in ("event_id", "team_id", "person_id"))
        if not all(isinstance(x, str) and x for x in (event, team, person)):
            return hold("invalid_nba_rotation_identity")
        current, prior = data["current"], data["reference"]
        if (current["event_id"] != event or not isinstance(prior["event_id"], str)
                or not prior["event_id"] or prior["event_id"] == event):
            return hold("rotation_event_mismatch")
        current_roles, prior_roles = _snapshot(current, team), _snapshot(prior, team)
        snap, start = instant(candidate["snapshot_utc"]), instant(candidate["start_utc"])
        as_of, prior_as_of = instant(current["as_of_utc"]), instant(prior["as_of_utc"])
        current_tip, prior_tip = instant(current["start_utc"]), instant(prior["start_utc"])
        if (current_tip != start or not now-timedelta(minutes=30) <= as_of <= snap <= now < start
                or not start-timedelta(days=14) <= prior_tip < as_of
                or not prior_tip-timedelta(minutes=60) <= prior_as_of < prior_tip):
            return hold("stale_future_or_invalid_rotation_time")
        # Do not infer that an omitted or replaced player is injured or out.
        if current_roles.keys() != prior_roles.keys() or current_roles.get(person) not in ACTIVE:
            return hold("rotation_player_scope_changed_or_target_not_active")
        if prior_roles.get(person) not in ACTIVE:
            return hold("no_recent_active_role_reference")
        ready = candidate["player_readiness_evidence"]
        scenarios = candidate["player_scenario_evidence"]
        if (ready.get("rotation_snapshot_sha256") != current["source_sha256"]
                or scenarios.get("rotation_snapshot_sha256") != current["source_sha256"]
                or not as_of <= instant(ready["minutes_projected_at_utc"]) <= snap
                or not as_of <= instant(scenarios["as_of_utc"]) <= snap):
            return hold("minutes_or_usage_projection_needs_current_lineup")
        changed = [p for p in current_roles if p != person and current_roles[p] != prior_roles[p]]
        return {"status": "REVIEW_ATTESTED_ROTATION_ONLY",
                "reference_role": prior_roles[person], "current_role": current_roles[person],
                "target_role_changed": prior_roles[person] != current_roles[person],
                "teammates_newly_out": sum(current_roles[p] == "out" for p in changed),
                "teammates_returning": sum(prior_roles[p] == "out" for p in changed),
                "teammates_switching_starter_bench": sum(
                    prior_roles[p] in ACTIVE and current_roles[p] in ACTIVE for p in changed),
                "minutes_scenarios": {"low": ready["minutes_low"],
                                      "base": ready["minutes_mean"], "high": ready["minutes_high"]},
                "lineup_as_of_utc": current["as_of_utc"],
                "independent_authentication": False,
                "probability_replaced": False}
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return hold("invalid_or_incomplete_rotation_packet")


def player_position_matchup_review(candidate, features, *, now):
    """Verify the matchup bucket still matches the reviewed pregame role."""
    def hold(code):
        return {"status": "HOLD", "blocker": code, "independent_authentication": False}

    try:
        evidence = candidate.get("nba_rotation_evidence")
        if not isinstance(evidence, dict) or evidence.get("version") != VERSION:
            return hold("missing_current_lineup_for_position_matchup")
        current = evidence["current"]
        team, player = candidate["team_id"], candidate["person_id"]
        roles = _snapshot(current, team)
        snap, start = instant(candidate["snapshot_utc"]), instant(candidate["start_utc"])
        lineup_at = instant(current["as_of_utc"])
        if (current["event_id"] != candidate["event_id"] or instant(current["start_utc"]) != start
                or not now-timedelta(minutes=30) <= lineup_at <= snap <= now < start):
            return hold("stale_or_wrong_event_position_lineup")
        entry = next((r for r in current["rotation"] if r["person_id"] == player), {})
        position = entry.get("position")
        if (roles.get(player) not in ACTIVE or position not in POSITIONS
                or entry.get("position_assignment_reviewed") is not True):
            return hold("current_player_position_uncertain")
        context = candidate["matchup_context"]
        raw = "reviewed_position_window" in context
        role = context["target_position_role"] if raw else context["position_defense"]
        position_at = instant(role["as_of_utc" if raw else "target_position_as_of_utc"])
        if (role.get("rotation_snapshot_sha256") != current["source_sha256"]
                or not lineup_at <= position_at <= snap):
            return hold("position_matchup_needs_current_lineup")
        if (role.get("position") != position or features.get("ctx_position_"+position) != 1):
            return hold("position_matchup_role_mismatch")
        stat, side = candidate["contract"].rsplit("_", 1)
        if side not in ("over", "under") or role.get("position_stat") != stat:
            return hold("position_matchup_stat_mismatch")
        return {"status": "REVIEW_ATTESTED_POSITION_MATCHUP_ONLY", "position": position,
                "stat": stat, "opponent_team_id": candidate["opponent_team_id"],
                "allowed_vs_league_ratio": features["ctx_positional_allowed_ratio"],
                "opponent_sample_games": int(features["ctx_position_sample_games"]),
                "scope": "team_vs_position_not_named_defender",
                "independent_authentication": False}
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return hold("invalid_position_matchup_lineup_evidence")
