"""Bounded official NBA CDN reconciliation for the existing V8 scoreboard.
A matching public result is not sportsbook settlement. Missing or conflicting
observations remain unavailable. No API keys, paid endpoints or model changes.
"""
from datetime import datetime, timezone
from urllib.request import Request, urlopen
import hashlib
import json
import math
import re
from zoneinfo import ZoneInfo
from v8_nba_slate_best_bets import _canonical

BASE = "https://cdn.nba.com/static/json/liveData"
SCOREBOARD = BASE + "/scoreboard/todaysScoreboard_00.json"
LIMIT = 5_000_000
NY = ZoneInfo("America/New_York")

def stamp(s):
    if not isinstance(s, str):
        raise ValueError("missing timestamp")
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError("missing timezone")
    return d.astimezone(timezone.utc)

def count(x):
    if type(x) is int and 0 <= x <= 300:
        return x
    raise ValueError("invalid count")

def get_json(url):
    req = Request(url, headers={"Accept": "application/json",
                                  "Cache-Control": "no-cache",
                                  "User-Agent": "FreddysPicksAI-research/1.0"})
    with urlopen(req, timeout=8) as r:
        data = r.read(LIMIT+1)
    if not 0 < len(data) <= LIMIT:
        raise ValueError("response size")
    return data

def decode(raw):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= LIMIT:
        raise ValueError("response size")
    d = json.loads(raw)
    if not isinstance(d, dict):
        raise ValueError("schema")
    return d

def source_age(payload, now):
    # A receipt clock is NOT the provider's update clock. Do not infer timezone.
    try:
        age = (now - stamp(payload["meta"]["time"])).total_seconds()
        return age if 0 <= age else None
    except (ValueError, TypeError, KeyError, OverflowError):
        return None

def side(team):
    return _canonical(str(team["teamCity"]) + " " + str(team["teamName"]))

def match(espn, game):
    return (side(game["homeTeam"]) == _canonical(espn["home_team"])
            and side(game["awayTeam"]) == _canonical(espn["away_team"])
            and abs((stamp(game["gameTimeUTC"]) -
                     stamp(espn["scheduled_start_et"])).total_seconds()) <= 1200)

def state(game):
    return {1:"pre", 2:"in", 3:"post"}.get(game["gameStatus"])

def scores(game):
    return (count(game["awayTeam"]["score"]), count(game["homeTeam"]["score"]))

def players(game):
    result = {}
    for key in ("homeTeam", "awayTeam"):
        for p in game[key]["players"]:
            pid = str(p["personId"])
            if not pid.isdigit() or pid in result:
                raise ValueError("ambiguous player")
            if str(p.get("played")) != "1":
                continue
            s = p["statistics"]
            result[pid] = {"name": str(p["name"]), "side": key[:-4],
                           "points": count(s["points"]),
                           "rebounds": count(s["reboundsTotal"]),
                           "assists": count(s["assists"]),
                           "threes": count(s["threePointersMade"])}
    return result

def reconcile(report, *, fetcher=get_json, clock=None):
    """Called on actual public collection, not local replay. Max 15 box requests."""
    now = clock or (lambda: datetime.now(timezone.utc))
    result = {"source": "NBA_CDN_AND_ESPN", "source_url": SCOREBOARD,
              "status":"UNAVAILABLE", "games":[], "settlement_verified":False}
    try:
        raw = fetcher(SCOREBOARD)
        payload = decode(raw)
        board = payload["scoreboard"]
        received = now()
        if board["gameDate"] != received.astimezone(NY).date().isoformat():
            raise ValueError("wrong scoreboard date")
        games = board["games"]
        if not isinstance(games,list) or len(games)>15:
            raise ValueError("invalid slate")
        result.update(status="OBSERVATION_ONLY", received_at=received.isoformat(),
                      scoreboard_sha256=hashlib.sha256(raw).hexdigest(),
                      provider_age_seconds=source_age(payload, received))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return result
    for e in report.get("games", []):
        row = {"espn_event_id":e["espn_event_id"], "matchup":e["matchup"],
               "status":"UNAVAILABLE", "player_stats":{}, "final_score":None,
               "live_score":None, "sportsbook_settlement_verified":False}
        result["games"].append(row)
        try:
            hits = [g for g in games if match(e,g)]
            if len(hits)!=1:
                row["status"]="UNMATCHED_OR_AMBIGUOUS_GAME"
                continue
            g = hits[0]
            gid = str(g["gameId"])
            if not re.fullmatch(r"\d{10}", gid):
                raise ValueError("invalid game id")
            row["nba_game_id"]=gid
            st = state(g)
            if st != e["source_event_state"]:
                row["status"]="SOURCE_STATE_DISAGREEMENT"
                continue
            if st=="pre":
                row["status"]="SCHEDULE_AGREEMENT_ONLY"
                continue
            if st not in ("in","post") or scores(g)!=(e["score_away"],e["score_home"]):
                row["status"]="SOURCE_SCORE_DISAGREEMENT"
                continue
            if st=="post" and (g["period"]<4 or scores(g)[0]==scores(g)[1]):
                raise ValueError("invalid final")
            # Final game-score agreement is independent of a missing player box.
            if st=="post":
                row.update(status="MATCHED_PUBLIC_FINAL", final_score=list(scores(g)))
            else:
                row["status"]="MATCHED_SCORE_FRESHNESS_UNVERIFIED"
            box_raw = fetcher(BASE + "/boxscore/boxscore_" + gid + ".json")
            box = decode(box_raw)
            box_game = box["game"]
            box_received = now()
            row["box_received_at"]=box_received.isoformat()
            row["box_sha256"]=hashlib.sha256(box_raw).hexdigest()
            if (str(box_game["gameId"])!=gid or not match(e,box_game)
                    or state(box_game)!=st or scores(box_game)!=scores(g)):
                row["box_status"]="BOX_SOURCE_DISAGREEMENT"
                continue
            row["box_status"]="MATCHED_OFFICIAL_BOX_OBSERVATION"
            if st=="in":
                age = source_age(box,box_received)
                board_age = source_age(payload,box_received)
                row["box_provider_age_seconds"]=age
                # Agreement alone cannot establish recency; no live totals on stale
                # or ambiguous source clocks or disagreeing period/clock.
                if (age is None or board_age is None or age>90 or board_age>90
                    or g["period"]!=box_game["period"] or g["period"]!=e["period"]
                    or g["gameClock"]!=box_game["gameClock"]):
                    row["box_status"]="LIVE_FRESHNESS_OR_CLOCK_UNVERIFIED"
                    continue
                row["status"]="MATCHED_RECENT_PUBLIC_SNAPSHOT"
                row["live_score"]=list(scores(g))
            row["player_stats"]=players(box_game)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            row["box_status"]="SOURCE_UNAVAILABLE_OR_INVALID"
    return result

def grade_leg(leg, row):
    """Exact public outcome indication only. No sportsbook or parlay settlement.
    leg: espn_event_id, market, side, line, player_id (for player markets).
    Supported full-game markets include overtime; use explicit half-lines or
    integer lines. A player milestone uses >=; no-play remains unknown.
    """
    if leg.get("espn_event_id")!=row.get("espn_event_id") or row.get("status")!="MATCHED_PUBLIC_FINAL":
        return "UNVERIFIED"
    try:
        a,h = row["final_score"]
        market, side_ = leg["market"], leg["side"]
        if market=="moneyline" and side_ in ("home","away"):
            diff = h-a if side_=="home" else a-h
        else:
            line=leg["line"]
            if type(line) not in (int,float) or not math.isfinite(line) or line*2!=int(line*2):
                return "UNVERIFIED"
            if market=="spread" and side_ in ("home","away"):
                diff=(h-a if side_=="home" else a-h)+line
            elif market=="total" and side_ in ("over","under"):
                diff=(a+h-line)*(1 if side_=="over" else -1)
            elif market in ("points","rebounds","assists","threes","pr","pa","ra","pra"):
                if row.get("box_status")!="MATCHED_OFFICIAL_BOX_OBSERVATION":
                    return "UNVERIFIED"
                p=row["player_stats"][str(leg["player_id"])]
                keys={"pr":("points","rebounds"),"pa":("points","assists"),
                      "ra":("rebounds","assists"),"pra":("points","rebounds","assists")}
                v=sum(p[k] for k in keys.get(market,(market,)))
                if side_=="at_least" and line>=0 and line==int(line):
                    return "PUBLIC_WIN" if v>=line else "PUBLIC_LOSS"
                if side_ not in ("over","under"):
                    return "UNVERIFIED"
                diff=(v-line)*(1 if side_=="over" else -1)
            else:
                return "UNVERIFIED"
        return "PUBLIC_WIN" if diff>0 else "PUBLIC_LOSS" if diff<0 else "PUBLIC_PUSH"
    except (KeyError, TypeError, ValueError, OverflowError):
        return "UNVERIFIED"
