"""Private offline StatsHawk receipt cache for Challenger research.

No API calls, no credentials, no automatic review attestations or training.
A receipt hash proves local integrity, not historical publication or settlement.
"""
import argparse
from datetime import datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path
import sqlite3

TOOLS = {
    "search_games", "get_box_score", "get_player_props", "get_team_roster",
    "get_injury_history", "get_odds_markets", "get_odds_spot",
    "get_odds_history", "search_player",
}
# Conservative reuse windows for mutable data. Older receipts stay archived.
TTL = {"search_games": 15, "get_box_score": 60, "get_player_props": 60,
       "get_team_roster": 15, "get_injury_history": 15,
       "get_odds_markets": 5, "get_odds_spot": 5, "get_odds_history": 15,
       "search_player": 1440}
SENSITIVE = {"api_key", "apikey", "authorization", "token", "password", "secret", "headers"}

def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False,
                      ensure_ascii=False).encode("utf-8")

def sha(data):
    return hashlib.sha256(data).hexdigest()

def instant(value):
    d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError("timezone required")
    return d.astimezone(timezone.utc)

def check_args(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in SENSITIVE:
                raise ValueError("credentials must not enter the cache")
            check_args(v)
    elif isinstance(obj, list):
        for v in obj:
            check_args(v)

def key(tool, args):
    if tool not in TOOLS or not isinstance(args, dict):
        raise ValueError("unsupported StatsHawk request")
    check_args(args)
    return sha(canonical({"provider": "StatsHawk", "tool": tool, "args": args}))

def connect(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS receipts (
        request_key TEXT NOT NULL, captured_utc TEXT NOT NULL,
        response_sha256 TEXT NOT NULL, request_json BLOB NOT NULL,
        response BLOB NOT NULL, PRIMARY KEY(request_key,captured_utc,response_sha256))""")
    return db

def store(db, tool, args, response, captured_utc, now=None):
    now = now or datetime.now(timezone.utc)
    captured = instant(captured_utc)
    if captured > now or not response or len(response) > 15_000_000:
        raise ValueError("invalid response size or future timestamp")
    decoded = json.loads(response)
    if not isinstance(decoded, (dict,list)) or not decoded:
        raise ValueError("nonempty JSON response required")
    # Reject common top-level error envelopes; caller must review actual success.
    if isinstance(decoded, dict) and (decoded.get("error") or decoded.get("errors")
            or decoded.get("success") is False or decoded.get("isError") is True):
        raise ValueError("provider error is not usable evidence")
    k = key(tool, args)
    digest = sha(response)
    with db:
        db.execute("INSERT OR IGNORE INTO receipts VALUES (?,?,?,?,?)",
                   (k,captured.isoformat(),digest,canonical({"tool":tool,"args":args}),response))
    return {"request_key":k,"response_sha256":digest,"captured_utc":captured.isoformat(),
            "review_only":True,"training_eligible":False}

def lookup(db, tool, args, now=None):
    now = now or datetime.now(timezone.utc)
    k = key(tool,args)
    rows = db.execute("SELECT captured_utc,response_sha256,response FROM receipts WHERE request_key=? ORDER BY captured_utc DESC",
                      (k,))
    for observed,digest,response in rows:
        if instant(observed) > now:
            continue
        if sha(response) != digest:
            raise ValueError("cache integrity failure")
        fresh = now-instant(observed) <= timedelta(minutes=TTL[tool])
        return {"status":"CACHE_HIT" if fresh else "STALE_ARCHIVE",
                "captured_utc":observed,"response_sha256":digest,
                "review_only":True,"training_eligible":False,
                "response":json.loads(response)}
    return {"status":"CACHE_MISS","training_eligible":False}

def plan(db, requests, remaining, reserve=1, now=None):
    """No requests executed. Costs must be externally verified upper bounds."""
    if type(remaining) is not int or type(reserve) is not int or min(remaining,reserve)<0:
        raise ValueError("invalid quota")
    budget=max(0,remaining-reserve)
    seen=set()
    result=[]
    for req in requests:
        tool,args=req["tool"],req["args"]
        k=key(tool,args)
        if k in seen:
            continue
        seen.add(k)
        state=lookup(db,tool,args,now)["status"]
        cost=req.get("verified_max_units")
        if state=="CACHE_HIT":
            decision="REUSE"
        elif req.get("missing_evidence") is not True:
            decision="SKIP_NOT_NEEDED"
        elif type(cost) is not int or cost<1:
            decision="HOLD_UNKNOWN_COST"
        elif cost>budget:
            decision="HOLD_QUOTA"
        else:
            decision="REVIEW_REQUEST"
            budget-=cost
        result.append({"request_key":k,"tool":tool,"args":args,"cache":state,
                       "decision":decision,"verified_max_units":cost})
    return {"requests":result,"unallocated_units":budget,"provider_calls":0,
            "training_eligible":False,"champion_001_modified":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",required=True,help="private SQLite path outside public repo")
    sub=p.add_subparsers(dest="command",required=True)
    for name in ("store","lookup"):
        cmd=sub.add_parser(name)
        cmd.add_argument("--tool",required=True,choices=sorted(TOOLS))
        cmd.add_argument("--args",required=True,help="JSON file of exact request arguments")
        if name=="store":
            cmd.add_argument("--response",required=True)
            cmd.add_argument("--captured-utc",required=True)
    cmd=sub.add_parser("plan")
    cmd.add_argument("--requests",required=True)
    cmd.add_argument("--remaining",required=True,type=int)
    cmd.add_argument("--reserve",type=int,default=1)
    a=p.parse_args()
    with connect(a.db) as db:
        if a.command=="plan":
            out=plan(db,json.loads(Path(a.requests).read_text()),a.remaining,a.reserve)
        else:
            args=json.loads(Path(a.args).read_text())
            if a.command=="store":
                out=store(db,a.tool,args,Path(a.response).read_bytes(),a.captured_utc)
            else:
                out=lookup(db,a.tool,args)
        print(json.dumps(out,indent=2,sort_keys=True))
if __name__=="__main__":
    main()
