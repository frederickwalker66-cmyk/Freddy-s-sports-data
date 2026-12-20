"""Point-in-time NBA schedule, defense and positional context, research only.

Inputs are source-review attestations, not proof of independent authentication.
No odds, betting splits, fixed betting boosts or postgame target data.
"""
from datetime import timedelta
from zoneinfo import ZoneInfo
import math
import re

from challenger_prospective_outcome_validation import instant

VERSION = "nba_rest_defense_position_v2"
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


def validate_position_rates(block, snapshot):
    """Require comparable, review-attested five-position rate numerators and denominators.

    This screens an external evidence contract, not the authenticity of its
    source bytes or a claim that projected positions are confirmed. The
    source must not backfill current roster positions into historical games.
    """
    require(block.get("position_basis") == "historical_game_specific_single_position"
            and block.get("target_position_basis") == "pregame_role_reviewed"
            and block.get("fallback_position_assignments") == 0
            and type(block.get("fallback_position_assignments")) is int
            and block.get("multi_position_double_counting") is False
            and block.get("assignment_coverage_complete") is True,
            "incompatible or incomplete historical position assignments")
    require(block.get("rate_method") == "sum_stat_per_100_opponent_offensive_possessions"
            and block.get("denominator_basis") == "reviewed_actual_possessions"
            and block.get("league_team_count") == 30
            and type(block.get("league_team_count")) is int,
            "incompatible possession basis or incomplete league baseline")
    for key in ("assignment_source_sha256", "league_baseline_source_sha256",
                "possession_source_sha256"):
        require(isinstance(block.get(key), str) and re.fullmatch(r"[0-9a-f]{64}", block[key]),
                "missing position or possession source digest")
    window_start = instant(block.get("window_start_utc"))
    window_end = instant(block.get("window_end_utc"))
    require(window_start < window_end <= instant(block["as_of_utc"]) <= snapshot,
            "invalid historical position window")
    require(block.get("baseline_window_start_utc") == block.get("window_start_utc")
            and block.get("baseline_window_end_utc") == block.get("window_end_utc")
            and block.get("baseline_rate_method") == block.get("rate_method")
            and block.get("baseline_position_basis") == block.get("position_basis"),
            "incomparable league baseline")
    sample = block["sample_games"]
    league_sample = block.get("league_sample_team_games")
    require(type(sample) is int and 5 <= sample <= 10000
            and type(league_sample) is int and sample <= league_sample <= 300000,
            "invalid positional sample counts")
    rates = []
    for prefix, games in (("opponent", sample), ("league", league_sample)):
        total = number(block.get(prefix+"_stat_total"), 0, 300*games)
        poss = number(block.get(prefix+"_offensive_possessions"), 60*games, 200*games)
        rate = 100*total/poss
        declared = number(block.get(prefix+"_allowed"), 0, 300)
        require(math.isclose(rate, declared, rel_tol=1e-9, abs_tol=0.000001),
                "position rate does not reconcile to totals and possessions")
        rates.append(rate)
    require(rates[1] > 0, "zero league baseline")
    return rates


def derive_matchup_features(row, *, market, defense_profile=None):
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
    require({team, opp} == {row.get("home_team_id"), row.get("away_team_id")},
            "matchup teams must match event home and away identities")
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
        if "reviewed_position_window" in context:
            require(p is None, "ambiguous positional evidence")
            from challenger_nba_position_aggregation import build_position_block
            role = context.get("target_position_role")
            require(isinstance(role, dict), "missing reviewed target role")
            require(all(role.get(k)==row.get(k) for k in
                        ("event_id","team_id","opponent_team_id","person_id","contract")),
                    "target role identity mismatch")
            require(role.get("position_stat") in
                    ("points","rebounds","assists","threes","points_rebounds",
                     "points_assists","rebounds_assists","pra")
                    and row["contract"] in (role["position_stat"]+"_over",role["position_stat"]+"_under"),
                    "target role statistic must match explicit contract")
            require(instant(role.get("as_of_utc"))<=snapshot, "future target role")
            require(start-timedelta(hours=2)<=instant(role.get("as_of_utc")),
                    "stale target role")
            require(isinstance(role.get("source_sha256"),str)
                    and re.fullmatch(r"[0-9a-f]{64}",role["source_sha256"]),
                    "missing target role source digest")
            p=build_position_block(context["reviewed_position_window"],
                dict(role,snapshot_utc=row["snapshot_utc"]), role["position_stat"],
                defense_profile=defense_profile)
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
        rate, league_rate = validate_position_rates(p, snapshot)
        out["ctx_positional_allowed_ratio"] = rate / league_rate
        out["ctx_position_sample_games"] = number(p["sample_games"], 5, 10000)
        out.update({"ctx_position_" + pos: int(pos == position) for pos in POSITIONS})
    return out


def pace_possession_review(row, *, market, context_features):
    """Auditable pregame pace/efficiency reference, not a fitted forecast.

    Both teams use the same reviewed actual possession definition and window.
    Overtime is normalized to 48 minutes. Historical blowouts are descriptive,
    not a probability of a future blowout or a fixed reduction to player minutes.
    """
    def hold(reason):
        return {"status":"HOLD","blocker":reason,"probability_replaced":False}
    if market not in ("spread","total","player_prop","player_combo"):
        return {"status":"NOT_APPLICABLE"}
    if not context_features:
        return hold("missing_versioned_matchup_context")
    try:
        from challenger_sportsdataio_ingestion_trust import reject_untrusted_quantitative_evidence
        block = row.get("pace_possession_evidence")
        if not isinstance(block,dict):
            return hold("missing_pace_possession_evidence")
        reject_untrusted_quantitative_evidence(block)
        snapshot, start = instant(row["snapshot_utc"]), instant(row["start_utc"])
        require(snapshot < start, "invalid_target_clock")
        require(all(isinstance(row.get(k),str) and row[k] and block.get(k)==row[k]
                    for k in ("event_id","team_id","opponent_team_id","contract")),
                "pace_identity_mismatch")
        require(row["team_id"] != row["opponent_team_id"], "duplicate_target_team")
        captured = evidence(block,snapshot)
        require(start-timedelta(hours=24)<=captured, "stale_pace_evidence")
        begin,end = instant(block["window_start_utc"]),instant(block["window_end_utc"])
        require(begin < end <= captured and begin >= start-timedelta(days=60)
                and end >= start-timedelta(days=7), "invalid_pace_window")
        require(block.get("possession_basis")=="reviewed_actual_team_possessions"
                and block.get("complete_game_coverage_reviewed") is True,
                "incompatible_possession_basis_or_coverage")
        def summarize(team_block, team_id):
            require(isinstance(team_block,dict) and team_block.get("team_id")==team_id,
                    "pace_team_identity_mismatch")
            team_captured=evidence(team_block,captured)
            require(end <= team_captured, "team_pace_window_not_observed")
            games=team_block.get("games")
            require(isinstance(games,list) and 5<=len(games)<=40,"insufficient_pace_sample")
            ids=set()
            minutes=off=defn=points=allowed=blowouts=0
            for g in games:
                require(isinstance(g,dict),"invalid_pace_game")
                key=g.get("event_id")
                require(isinstance(key,str) and key and key!=row["event_id"] and key not in ids
                        and g.get("team_id")==team_id and g.get("status")=="final",
                        "invalid_or_duplicate_pace_game")
                ids.add(key)
                tip,final=instant(g["start_utc"]),instant(g["final_observed_utc"])
                require(begin<=tip<end and tip<final<=team_captured,"postgame_or_future_pace_leakage")
                duration=g.get("duration_minutes")
                require(type(duration) is int and 48<=duration<=78 and (duration-48)%5==0,
                        "invalid_regulation_or_overtime_duration")
                op,dp=g.get("offensive_possessions"),g.get("defensive_possessions")
                require(all(type(v) is int and 50<=v<=220 for v in (op,dp))
                        and abs(op-dp)<=5,"invalid_actual_possession_counts")
                pf,pa=g.get("points_for"),g.get("points_against")
                require(all(type(v) is int and 0<=v<=250 for v in (pf,pa)) and pf!=pa,
                        "invalid_final_points")
                minutes+=duration;off+=op;defn+=dp;points+=pf;allowed+=pa
                blowouts+=int(abs(pf-pa)>=20)
            return {"games":len(games),"pace_per_48":48*(off+defn)/(2*minutes),
                    "off_rating":100*points/off,"def_rating":100*allowed/defn,
                    "historical_abs_margin_ge_20_rate":blowouts/len(games)}
        a=summarize(block["team"],row["team_id"])
        b=summarize(block["opponent"],row["opponent_team_id"])
        pace=(a["pace_per_48"]+b["pace_per_48"])/2
        # Symmetric arithmetic references are deliberately not learned predictions.
        ar=(a["off_rating"]+b["def_rating"])/2
        br=(b["off_rating"]+a["def_rating"])/2
        return {"status":"REVIEW_ATTESTED_PACE_DIAGNOSTIC_ONLY",
                "team":a,"opponent":b,"regulation_possessions_reference":pace,
                "regulation_total_points_reference":pace*(ar+br)/100,
                "regulation_team_margin_reference":pace*(ar-br)/100,
                "reference_method":"arithmetic_mean_of_reviewed_historical_rates",
                "future_blowout_probability":None,"player_minutes_adjustment":None,
                "overtime_probability":None,"probability_replaced":False,
                "independent_authentication":False,"bet_ready":False}
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return hold("invalid_or_incomplete_pace_evidence")
