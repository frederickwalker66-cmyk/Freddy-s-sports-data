"""Bounded authenticated StatsHawk REST intake, review only.

One explicit missing-evidence request per invocation. No retries, no automatic
paging, no API key in arguments or receipts. Never creates training rows.
Quota observation is supplied externally, not independently authenticated.
"""
import argparse
from datetime import date, datetime, timezone, timedelta
import json
import os
import re
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from research.statshawk_cache import connect, lookup, store, instant

BASE = "https://api.statshawk.ai"
COST = {"search_games":2, "get_box_score":2, "get_odds_markets":1,
        "get_odds_spot":5, "get_odds_history":10}
MAX_BYTES = 15_000_000

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def route(tool, args):
    if tool not in COST or not isinstance(args, dict):
        raise ValueError("unsupported request")
    if tool == "search_games":
        if set(args) != {"season","date"} or type(args["season"]) is not int:
            raise ValueError("exact NBA season and date required")
        day = date.fromisoformat(args["date"])
        if args["season"] not in (day.year, day.year-1):
            raise ValueError("invalid season")
        return "/v1/competitions/nba/editions/"+str(args["season"])+"/contests?"+urlencode({"date":day.isoformat()})
    ident=args.get("contest_id")
    if not isinstance(ident,str) or not re.fullmatch(r"cst_[A-Za-z0-9]{8,64}",ident):
        raise ValueError("canonical contest id required")
    suffix={"get_box_score":"/boxscore","get_odds_markets":"/odds/markets",
            "get_odds_spot":"/odds","get_odds_history":"/odds/history"}[tool]
    extra=set(args)-{"contest_id"}
    allowed={"books","markets","measure","period"} if tool in ("get_odds_spot","get_odds_history") else set()
    if tool=="get_odds_history":
        allowed|={"since","before","cursor","interval","limit"}
        if not (args.get("markets") or args.get("measure")):
            raise ValueError("scoped history required")
    if extra-allowed:
        raise ValueError("unexpected query parameter")
    params={}
    for k in sorted(extra):
        v=args[k]
        if k=="limit":
            if type(v) is not int or not 1<=v<=100:
                raise ValueError("invalid limit")
        elif not isinstance(v,str) or not v or len(v)>1024:
            raise ValueError("invalid query value")
        params[k]=v
    if tool=="get_odds_history" and "limit" not in params:
        params["limit"]=50
    return "/v1/contests/"+ident+suffix+("?" + urlencode(params) if params else "")

def run(db, request, *, key=None, execute=False, now=None, opener=None):
    clock=now or datetime.now(timezone.utc)
    tool=request["tool"]
    args=request["args"]
    path=route(tool,args)
    cache_args={"transport":"rest-v1","path":path}
    result={"provider":"StatsHawk","tool":tool,"documented_units":COST[tool],
            "provider_calls":0,"training_eligible":False,
            "independent_provenance_verified":False,"champion_001_modified":False}
    cached=lookup(db,tool,cache_args,clock)
    if cached["status"]=="CACHE_HIT":
        return dict(result,status="CACHE_HIT",response_sha256=cached["response_sha256"])
    if request.get("missing_evidence") is not True:
        return dict(result,status="HOLD_NOT_REQUIRED")
    if not execute:
        return dict(result,status="HOLD_EXECUTION_NOT_AUTHORIZED")
    remaining=request.get("units_remaining")
    try:
        checked=instant(request["quota_checked_at_utc"])
    except (KeyError,ValueError,TypeError,AttributeError):
        return dict(result,status="HOLD_QUOTA_UNVERIFIED")
    if type(remaining) is not int or remaining<0 or not clock-timedelta(minutes=5)<=checked<=clock:
        return dict(result,status="HOLD_QUOTA_UNVERIFIED")
    if remaining-1<COST[tool]:
        return dict(result,status="HOLD_QUOTA")
    if not key:
        return dict(result,status="HOLD_MISSING_SECRET")
    req=Request(BASE+path,headers={"X-API-Key":key,"Accept":"application/json"})
    opener=opener or build_opener(NoRedirect())
    result["provider_calls"]=1
    try:
        with opener.open(req,timeout=20) as response:
            raw=response.read(MAX_BYTES+1)
            header=response.headers.get("X-Account-Quota-Remaining")
    except HTTPError as exc:
        return dict(result,status="HOLD_HTTP_"+str(exc.code))
    except (URLError,TimeoutError,OSError):
        return dict(result,status="HOLD_NETWORK")
    captured=datetime.now(timezone.utc)
    try:
        decoded=json.loads(raw)
        if not isinstance(decoded,dict) or decoded.get("data") is None:
            raise ValueError("missing response data")
        receipt=store(db,tool,cache_args,raw,captured.isoformat(),captured)
    except (ValueError,TypeError):
        return dict(result,status="HOLD_INVALID_RESPONSE")
    return dict(result,status="CAPTURED_REVIEW_ONLY",
                response_sha256=receipt["response_sha256"],captured_utc=receipt["captured_utc"],
                quota_remaining_after=int(header) if header and header.isdecimal() else None)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",required=True)
    p.add_argument("--request",required=True)
    p.add_argument("--execute",action="store_true")
    p.add_argument("--summary",required=True)
    a=p.parse_args()
    from pathlib import Path
    request=json.loads(Path(a.request).read_text(encoding="utf-8"))
    with connect(a.db) as db:
        result=run(db,request,key=os.environ.get("STATSHAWK_API_KEY"),execute=a.execute)
    target=Path(a.summary)
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(json.dumps(result,sort_keys=True))
if __name__=="__main__":
    main()
