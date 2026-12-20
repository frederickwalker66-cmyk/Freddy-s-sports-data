"""Build v2 positional allowance features from a reviewed, complete league window.

Inputs remain review attestations, never independently certified by this code.
Separate historical assignment and actual possession source bytes are required.
No per-game DvP, estimated possessions, current-roster backfill or fallback slots.
"""
from collections import defaultdict
import hashlib
import json
import math
from challenger_nba_matchup_context import POSITIONS, require, validate_position_rates
from challenger_prospective_outcome_validation import instant

STATS={"points":("pts",),"rebounds":("reb",),"assists":("ast",),
       "threes":("tpm",),"points_rebounds":("pts","reb"),
       "points_assists":("pts","ast"),"rebounds_assists":("reb","ast"),
       "pra":("pts","reb","ast")}
BASE=("pts","reb","ast","tpm")


def canonical_hash(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),
                                    allow_nan=False).encode()).hexdigest()


def sha(value):
    return isinstance(value,str) and len(value)==64 and all(c in "0123456789abcdef" for c in value)


def aggregate(window, snapshot_utc):
    """Aggregate identical five-slot and opponent-offensive-possession definitions.

    The independently reviewed game manifest must enumerate all completed games
    in the window. Exact equality with supplied game IDs is mandatory.
    Each game has two offensive team records; defense is the opposing team.
    """
    snapshot=instant(snapshot_utc)
    lo,hi,observed=(instant(window[k]) for k in ("window_start_utc","window_end_utc","as_of_utc"))
    require(lo<hi<=observed<=snapshot,"invalid positional window")
    require(window.get("reviewed_complete_game_manifest") is True
            and window.get("reviewed_actual_possessions") is True
            and window.get("historical_positions_reviewed") is True
            and window.get("position_basis")=="historical_game_specific_single_position"
            and window.get("fallback_position_assignments")==0
            and type(window.get("fallback_position_assignments")) is int,
            "unreviewed or incompatible positional evidence")
    for key in ("manifest_source_sha256","assignment_source_sha256","possession_source_sha256"):
        require(sha(window.get(key)),"missing source digest")
    teams=window["league_team_ids"]
    require(isinstance(teams,list) and len(teams)==30 and len(set(teams))==30
            and all(isinstance(t,str) and t for t in teams),"league coverage must be 30 unique team IDs")
    manifest=window["expected_final_event_ids"]
    games=window["games"]
    require(isinstance(manifest,list) and 0<len(manifest)<=1500 and len(set(manifest))==len(manifest)
            and isinstance(games,list) and len(games)==len(manifest),"invalid game manifest")
    seen=set()
    buckets=defaultdict(lambda:{"games":0,"possessions":0,"stat_totals":dict.fromkeys(STATS,0)})
    for g in games:
        key=g["event_id"]
        require(key in manifest and key not in seen,"unlisted or duplicate game")
        seen.add(key)
        tip,final=instant(g["start_utc"]),instant(g["final_observed_utc"])
        require(lo<=tip<final<=hi and g.get("status")=="final","future or unsettled game")
        sides=g["offenses"]
        require(isinstance(sides,list) and len(sides)==2,"missing two team records")
        ids=[x["team_id"] for x in sides]
        require(len(set(ids))==2 and all(t in teams for t in ids),"invalid game teams")
        all_people=set()
        for offense,defense in zip(sides,reversed(ids)):
            poss=offense["actual_offensive_possessions"]
            require(type(poss) is int and 60<=poss<=200,"invalid actual offensive possessions")
            require(sha(offense.get("box_source_sha256")),"missing box source")
            players=offense["players"]
            require(isinstance(players,list) and 5<=len(players)<=20,"invalid player coverage")
            grouped={p:dict.fromkeys(BASE,0) for p in POSITIONS}
            used=set()
            for player in players:
                person=player["person_id"]
                position=player["position"]
                require(isinstance(person,str) and person and person not in all_people
                        and position in POSITIONS and player.get("historical_assignment_reviewed") is True
                        and player.get("assignment_source_sha256")==window["assignment_source_sha256"],
                        "invalid or duplicate historical player assignment")
                all_people.add(person)
                used.add(position)
                for stat in BASE:
                    val=player[stat]
                    require(type(val) is int and 0<=val<=200,"invalid player box count")
                    grouped[position][stat]+=val
            require(used==set(POSITIONS),"incomplete five-position coverage")
            for stat in BASE:
                total=offense["official_player_stat_totals"][stat]
                require(type(total) is int and total==sum(x[stat] for x in grouped.values()),
                        "position totals do not reconcile to reviewed player box totals")
            for position,counts in grouped.items():
                b=buckets[(defense,position)]
                b["games"]+=1
                b["possessions"]+=poss
                for stat,components in STATS.items():
                    b["stat_totals"][stat]+=sum(counts[c] for c in components)
    require(seen==set(manifest),"missing reviewed final events")
    require(all(buckets[(t,p)]["games"]>=5 for t in teams for p in POSITIONS),
            "incomplete league or team samples")
    league={}
    for p in POSITIONS:
        members=[buckets[(t,p)] for t in teams]
        league[p]={"games":sum(b["games"] for b in members),
                   "possessions":sum(b["possessions"] for b in members),
                   "stat_totals":{s:sum(b["stat_totals"][s] for b in members) for s in STATS}}
    return {"window_sha256":canonical_hash(window),"league":league,"teams":{
        t:{p:buckets[(t,p)] for p in POSITIONS} for t in teams},
        "review_attested_only":True,"independent_authentication":False,
        "certified_prediction":False,"bet_ready":False}


def summarize_defense_profile(aggregated, opponent, stat, window):
    """Describe all five positions using the same verified-as-of sample."""
    require(stat in STATS and opponent in aggregated["teams"], "unsupported defense profile")
    rows = []
    for pos in POSITIONS:
        team, league = aggregated["teams"][opponent][pos], aggregated["league"][pos]
        team_rate = 100 * team["stat_totals"][stat] / team["possessions"]
        league_rate = 100 * league["stat_totals"][stat] / league["possessions"]
        rows.append({"position": pos, "opponent_allowed_per_100": team_rate,
                     "league_allowed_per_100": league_rate,
                     "allowed_vs_league_ratio": team_rate / league_rate if league_rate > 0 else None,
                     "opponent_sample_games": team["games"],
                     "opponent_possessions": team["possessions"],
                     "league_sample_team_games": league["games"]})
    return {"status": "REVIEW_ATTESTED_DEFENSE_PROFILE_ONLY",
            "opponent_team_id": opponent, "stat": stat, "rows": rows,
            "window_start_utc": window["window_start_utc"],
            "window_end_utc": window["window_end_utc"],
            "as_of_utc": window["as_of_utc"], "unit": "stat_per_100_offensive_possessions",
            "independent_authentication": False, "probability_replaced": False}


def build_position_block(window, candidate, stat, *, defense_profile=None):
    """Build the exact existing v2 feature contract; no alternative model fit."""
    require(stat in STATS,"unsupported positional stat")
    require(candidate.get("position_stat")==stat
            and candidate.get("target_position_basis")=="pregame_role_reviewed"
            and candidate.get("roster_position_reviewed") is True,
            "target role or market statistic not reviewed")
    require(candidate.get("position") in POSITIONS,"invalid target position")
    require(candidate.get("team_id")!=candidate.get("opponent_team_id")
            and candidate.get("team_id") in window["league_team_ids"],
            "invalid target team")
    require(candidate.get("event_id") not in window["expected_final_event_ids"],"target event leakage")
    out=aggregate(window,candidate["snapshot_utc"])
    pos=candidate["position"]
    team=out["teams"][candidate["opponent_team_id"]][pos]
    league=out["league"][pos]
    def rate(b): return 100*b["stat_totals"][stat]/b["possessions"]
    p={k:candidate[k] for k in ("person_id","team_id","opponent_team_id","position","contract",
                                "roster_position_reviewed","target_position_basis")}
    p.update(as_of_utc=window["as_of_utc"],source_sha256=out["window_sha256"],
        assignment_source_sha256=window["assignment_source_sha256"],
        possession_source_sha256=window["possession_source_sha256"],
        league_baseline_source_sha256=canonical_hash(league),
        position_basis="historical_game_specific_single_position",
        fallback_position_assignments=0,multi_position_double_counting=False,
        assignment_coverage_complete=True,rate_method="sum_stat_per_100_opponent_offensive_possessions",
        denominator_basis="reviewed_actual_possessions",league_team_count=30,
        window_start_utc=window["window_start_utc"],window_end_utc=window["window_end_utc"],
        baseline_window_start_utc=window["window_start_utc"],baseline_window_end_utc=window["window_end_utc"],
        baseline_rate_method="sum_stat_per_100_opponent_offensive_possessions",
        baseline_position_basis="historical_game_specific_single_position",
        sample_games=team["games"],league_sample_team_games=league["games"],
        opponent_stat_total=team["stat_totals"][stat],league_stat_total=league["stat_totals"][stat],
        opponent_offensive_possessions=team["possessions"],league_offensive_possessions=league["possessions"],
        opponent_allowed=rate(team),league_allowed=rate(league),unit="stat_per_100_possessions")
    validate_position_rates(p,instant(candidate["snapshot_utc"]))
    if defense_profile is not None:
        defense_profile.update(summarize_defense_profile(out, candidate["opponent_team_id"], stat, window))
    return p
