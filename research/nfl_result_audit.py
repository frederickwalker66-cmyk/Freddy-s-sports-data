"""Research results from public score and box snapshots. Never book settlement.

Use nfl_results[event_id] = {"score": {...}, "box": {...}}. Each observation
has source, event_id, status, observed_at, home, away, home_score, away_score.
A player box also carries players[person_id] with team, played, rushing_attempts
and/or touchdowns_scored (all scores by that player, excluding passing TDs).
Missing data, a live game or disagreement keeps the selection pending.
"""
from datetime import datetime, timezone
from scripts.certify_sharp_edge import parse_time


def _number(value):
    return type(value) is int and value >= 0


def _grade(quote, result, now):
    event = quote["event_id"]
    start = parse_time(quote["event_start_at"])
    team = quote["team"]
    score = result["score"]
    market, side, line = quote["market"], quote["side"], quote["line"]
    if (not isinstance(event, str) or not event or not isinstance(team, str) or not team
            or not start or start >= now or type(line) not in (int, float)
            or not -10000 < line < 10000):
        return "PENDING", "invalid_event_or_line"
    sources = [score] if market == "point_spread" else [score, result["box"]]
    for row in sources:
        stamp = parse_time(row["observed_at"])
        if (row["event_id"] != event or not stamp or not start <= stamp <= now
                or not isinstance(row["source"], str) or not row["source"].strip()
                or not _number(row["home_score"]) or not _number(row["away_score"])
                or not all(isinstance(row[k], str) and row[k] for k in ("home", "away"))
                or row["home"] == row["away"] or team not in (row["home"], row["away"])):
            return "PENDING", "invalid_event_or_source"
        if row["status"] != "final":
            return "PENDING", "awaiting_final"
        if any(row[k] != score[k] for k in ("home", "away", "home_score", "away_score")):
            return "PENDING", "conflicting_final_scores"
    if market == "point_spread":
        if side not in ("home", "away") or score[side] != team:
            return "PENDING", "team_side_mismatch"
        actual = score[side + "_score"] - score[("away" if side == "home" else "home") + "_score"]
        margin = actual + line
    else:
        person = quote["person_id"]
        player = result["box"]["players"][person]
        if not isinstance(person, str) or not person or player["team"] != team or player["played"] is not True:
            return "PENDING", "player_not_confirmed"
        if market == "player_rushing_attempts" and side in ("over", "under"):
            actual = player["rushing_attempts"]
            margin = (actual - line) * (1 if side == "over" else -1)
        elif market == "player_anytime_touchdown" and side == "yes" and line == 0.5:
            actual = player["touchdowns_scored"]
            margin = actual - line
        else:
            return "PENDING", "unsupported_market"
        if not _number(actual):
            return "PENDING", "missing_player_stat"
    return ("WIN" if margin > 0 else "LOSS" if margin < 0 else "PUSH"), actual


def audit(snapshot, now=None):
    now = now or datetime.now(timezone.utc)
    rows = []
    for i, item in enumerate(snapshot["selections"], 1):
        sport = item.get("sport") or item.get("league") or snapshot.get("sport")
        if str(sport).lower() not in ("nfl", "run_nfl", "run_nfl_props_edge"):
            continue
        try:
            quote = item["quote"]
            game = snapshot["nfl_results"][quote["event_id"]]
            grade, detail = _grade(quote, game, now)
        except (KeyError, TypeError, AttributeError, ValueError, OverflowError):
            grade, detail = "PENDING", "missing_or_invalid_observation"
        rows.append({"leg": i, "selection": item.get("selection"), "result": grade,
                     "reason" if grade == "PENDING" else "actual": detail})
    return {"rows": rows, "counts": {k: sum(row["result"] == k for row in rows)
            for k in ("WIN", "LOSS", "PUSH", "PENDING")}, "settlement_verified": False,
            "source": "supplied_research_snapshots", "certified_predictions": 0}
