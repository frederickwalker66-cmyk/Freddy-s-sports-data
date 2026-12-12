"""Map actual StatsHawk captures into a quarantined NBA context review packet.

This adapter is deliberately NOT a source of independently authenticated
historical pregame rows. Provider output and GitHub capture time are not
proof of publication time, full schedule coverage, official possessions,
or historical position assignments. Never pass this output to train_engine.
"""
import argparse
from collections import defaultdict
from datetime import timedelta
import hashlib
import json
from pathlib import Path

from challenger_prospective_outcome_validation import instant
from challenger_nba_matchup_context import ET


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def raw_digest(raw):
    require(isinstance(raw, str), "missing raw source response")
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def load_packet(path, kind):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size < 10000000,
            "unsafe source packet")
    data = json.loads(path.read_text(encoding="utf-8"))
    require(data.get("record_type") == "statshawk_nba_"+kind+"_capture_review_only"
            and data.get("provider") == "StatsHawk"
            and data.get("qualified_for_training") is False
            and data.get("bet_ready") is False
            and data.get("champion_001_modified") is False, "unsafe source packet")
    return data


def box_totals(box, game):
    """Estimated possessions from player box totals; NOT official possessions."""
    require(box.get("game_id") == game["game_id"] and box.get("finalized") is True
            and box.get("status") == "final" and game["status"] == "final",
            "non-final or mismatched box")
    teams = {}
    for side in ("home","away"):
        team = box[side]
        tid = game[side+"_team_id"]
        require(team["team_id"] == tid and team["score"] == game[side+"_score"]
                and type(team["score"]) is int, "box/schedule score mismatch")
        totals = defaultdict(float)
        people = set()
        for player in box["players"]:
            if player["team_id"] != tid:
                continue
            require(player["person_id"] not in people, "duplicate player")
            people.add(player["person_id"])
            phases = [p["measures"] for p in player["phases"] if p["phase"] == "basketball_player_game"]
            require(len(phases)<=1,"duplicate stat phase")
            if not phases:
                continue
            m=phases[0]
            for key in ("fga","fta","oreb","tov","pts","min"):
                val=m.get(key)
                require(type(val) in (int,float) and 0<=val<=500,"missing box measure")
                totals[key]+=val
        require(totals["pts"]==team["score"] and totals["min"]>=230,"incomplete player box")
        possessions=totals["fga"]+.44*totals["fta"]-totals["oreb"]+totals["tov"]
        require(60<=possessions<=200,"implausible estimated possessions")
        teams[tid]={"points":team["score"],"estimated_possessions":possessions}
    return teams


def review_positions(path, games, boxes, observed):
    """Check separately observed listed starting slots; never infer on-court defense."""
    if not path.exists():
        return {"matched_player_rows":0,"games":0,"training_eligible":False}
    require(path.is_file() and not path.is_symlink() and path.stat().st_size<1000000,
            "unsafe position review packet")
    raw=path.read_text(encoding="utf-8")
    p=json.loads(raw)
    require(p.get("record_type")=="nba_game_position_cross_source_review_only"
            and p.get("qualified_for_training") is False and p.get("bet_ready") is False
            and p.get("certified_prediction") is False
            and p.get("champion_001_modified") is False
            and p.get("source_publication_timestamp_authenticated") is False,
            "unsafe position review packet")
    # Date-only source observation cannot establish a precise pregame timestamp.
    require(p["observed_date"]<=observed.astimezone(ET).date().isoformat(),
            "position review from later date")
    seen=set()
    matched=[]
    for row in p["games"]:
        key=row["event_id"]
        g=games[key]
        b,sha=boxes[key]
        require(key not in seen and g["status"]=="final" and instant(g["kickoff"])<observed,
                "invalid historical position event")
        require(instant(g["kickoff"]).astimezone(ET).date().isoformat()==row["date"],
                "position event date mismatch")
        require(row["team_id"]==b["away"]["team_id"] and row["team_score"]==b["away"]["score"]
                and row["opponent_score"]==b["home"]["score"],"position event score mismatch")
        require(len(row["players"])==5 and {x["position"] for x in row["players"]}=={"PG","SG","SF","PF","C"},
                "incomplete or duplicate starting slots")
        require(len({x["person_id"] for x in row["players"]})==5,"duplicate player identity")
        for player in row["players"]:
            candidates=[x for x in b["players"] if x["person_id"]==player["person_id"]
                        and x["team_id"]==row["team_id"]]
            require(len(candidates)==1,"position player identity mismatch")
            actual=candidates[0]
            measures=[x["measures"] for x in actual["phases"] if x["phase"]=="basketball_player_game"]
            require(actual["player_name"]==player["name"] and len(measures)==1
                    and all(measures[0][k]==player[k] for k in ("pts","reb","ast")),
                    "position source box-score mismatch")
            matched.append({"event_id":key,"person_id":player["person_id"],"position":player["position"]})
        seen.add(key)
    return {"matched_player_rows":len(matched),"games":len(seen),"rows":matched,
            "review_packet_sha256":raw_digest(raw),"position_scope":"listed starting slot only",
            "training_eligible":False,"defender_assignment_verified":False,
            "league_positional_rate_available":False}


def audit(root, date, event_id, capture_completed_at):
    observed=instant(capture_completed_at)
    schedule_packets=[load_packet(root/f"{date}-schedule-part{i}.json","schedule") for i in (1,2,3)]
    box_packets=[load_packet(root/f"{date}-box-part{i}.json","box") for i in (1,2)]
    roster=load_packet(root/f"{date}-roster-quotes.json","roster_quote")
    for p in schedule_packets+box_packets+[roster]:
        require(instant(p["capture_started_not_before_utc"])<=observed,
                "capture timestamp precedes start")
    days={}
    games={}
    for packet in schedule_packets:
        require(not packet.get("errors"),"incomplete schedule capture")
        for record in packet["records"]:
            raw=record["raw_response"]
            result=json.loads(raw)
            day=record["date"]
            require(result["league"]=="nba" and result["date"]==day and day not in days,
                    "schedule identity or duplicate date")
            days[day]=raw_digest(raw)
            for g in result["games"]:
                require(g["game_id"] not in games,"duplicate schedule event")
                games[g["game_id"]]=g
    target=games[event_id]
    start=instant(target["kickoff"])
    require(target["status"]=="scheduled" and observed<start,"capture not pregame")
    event_day=start.astimezone(ET).date()
    expected={(event_day-timedelta(days=i)).isoformat() for i in range(15)}
    require(set(days)==expected,"missing required daily schedule capture")
    require(roster["event_id"]==event_id,"roster capture event mismatch")
    boxes={}
    for packet in box_packets:
        for record in packet["records"]:
            raw=record["raw_response"]
            b=json.loads(raw)
            key=record["game_id"]
            require(key==b["game_id"] and key not in boxes and key in games,"invalid box identity")
            boxes[key]=(b,raw_digest(raw))
    rosters={}
    for record in roster["rosters"]:
        raw=record["raw_response"]
        data=json.loads(raw)
        require(record["team_id"]==data["team_id"] and data["team_id"] not in rosters,
                "invalid roster identity")
        rosters[data["team_id"]]=(data,raw_digest(raw))
    position_review=review_positions(root/f"{date}-position-review.json",games,boxes,observed)
    output=[]
    for side in ("home","away"):
        tid=target[side+"_team_id"]
        require(tid in rosters,"missing target roster")
        prior=sorted((g for g in games.values() if g["status"]=="final"
            and tid in (g["home_team_id"],g["away_team_id"])
            and instant(g["kickoff"])<observed),key=lambda g:instant(g["kickoff"]))
        require(prior,"missing prior games")
        last=instant(prior[-1]["kickoff"])
        gap=(event_day-last.astimezone(ET).date()).days
        require(gap>=1,"invalid rest window")
        points=poss=0.
        reconciled=[]
        rejected=[]
        for g in prior:
            key=g["game_id"]
            try:
                box,sha=boxes[key]
                totals=box_totals(box,g)
                opp=next(k for k in totals if k!=tid)
                points+=totals[opp]["points"]
                # Opponent offensive possessions are estimated from its own box.
                poss+=totals[opp]["estimated_possessions"]
                reconciled.append({"event_id":key,"box_response_sha256":sha})
            except (ValueError,KeyError,TypeError,StopIteration):
                rejected.append(key)
        r,roster_sha=rosters[tid]
        output.append({"team_id":tid,"team_name":target[side+"_team"],
            "rest_days_calendar":gap-1,"back_to_back":gap==1,
            "hours_since_prior_tip":(start-last).total_seconds()/3600,
            "three_in_four":sum(1 for g in prior if 1<=(event_day-instant(g["kickoff"]).astimezone(ET).date()).days<=3)>=2,
            "prior_games_in_captured_window":len(prior),"box_games_reconciled":len(reconciled),
            "box_games_rejected":rejected,"box_lineage":reconciled,
            "estimated_def_rating_per_100":round(100*points/poss,2) if len(reconciled)>=5 and not rejected else None,
            "defense_method":"opponent_points_per_100_estimated_box_possessions_not_official_rating",
            "roster_response_sha256":roster_sha,"roster_player_count":len(r["players"]),
            "position_labels_observed":sorted({p["position"] for p in r["players"] if p.get("position")}),
            "historical_position_defense":None})
    quotes=json.loads(roster["odds_raw_response"])
    require(quotes.get("contest_id")==event_id and isinstance(quotes.get("items"),list),"quote identity mismatch")
    return {"status":"HOLD","record_type":"nba_context_source_review_only",
        "event_id":event_id,"capture_completed_at_self_reported_utc":observed.isoformat(),
        "start_utc":start.isoformat(),"schedule_dates_captured":len(days),
        "schedule_response_sha256":days,"teams":output,"historical_position_source_review":position_review,
        "rest_advantage_home_days":output[0]["rest_days_calendar"]-output[1]["rest_days_calendar"],
        "tipoff_interval_advantage_home_hours":output[0]["hours_since_prior_tip"]-output[1]["hours_since_prior_tip"],
        "draftkings_quote_count":len(quotes["items"]),"quote_response_sha256":raw_digest(roster["odds_raw_response"]),
        "blocked_by":["independent source/timestamp authentication","official possessions or reviewed estimator contract",
            "game-time five-position assignments and comparable league positional allowance",
            "executable paired DraftKings prices","independently qualified historical pregame features and outcomes"],
        "qualified_for_training":False,"certified_prediction":False,
        "bet_ready":False,"champion_001_modified":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--date",required=True)
    parser.add_argument("--event",required=True)
    parser.add_argument("--capture-completed-at",required=True)
    args=parser.parse_args()
    print(json.dumps(audit(args.root,args.date,args.event,args.capture_completed_at),indent=2,sort_keys=True))


if __name__=="__main__":
    main()
