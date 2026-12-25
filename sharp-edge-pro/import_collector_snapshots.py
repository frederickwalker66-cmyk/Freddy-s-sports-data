"""Offline, fail-closed adapter for existing collector.py SharpAPI DK JSONL.
No network requests, no invented odds, no model predictions.
"""
import argparse
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

SPORTS={"nba","nfl","nhl","mlb","ncaaf","ncaab","mls","uefa_champions_league"}
def instant(value):
    if not isinstance(value,str): raise ValueError("missing timestamp")
    dt=datetime.fromisoformat(value.replace("Z","+00:00"))
    if dt.tzinfo is None: raise ValueError("timezone required")
    return dt.astimezone(timezone.utc)

def convert(source, destination):
    source=Path(source)
    if not source.is_file() or not source.name.startswith("sharpapi_dk_") or source.suffix!=".jsonl":
        raise ValueError("Expected original sharpapi_dk_*.jsonl capture")
    groups=defaultdict(list)
    rejected=0
    for line in source.read_text(encoding="utf8").splitlines():
        if not line.strip():continue
        try:
            row=json.loads(line)
            if not isinstance(row,dict) or row.get("record_type")!="pregame_odds_observation":
                raise ValueError("not an observation")
            sport=row.get("league")
            if sport not in SPORTS or row.get("sportsbook")!="DraftKings" or row.get("is_live") is not False:
                raise ValueError("unverified sport/book/live state")
            start=instant(row.get("event_start_time"))
            captured=instant(row.get("timestamp"))
            received=instant(row.get("recorded_at"))
            if not (captured<=received<start) or (received-captured).total_seconds()>900:
                raise ValueError("stale or post-start")
            odds=row.get("odds_american")
            if isinstance(odds,bool) or not isinstance(odds,(int,float)) or abs(odds)<100:
                raise ValueError("invalid price")
            if not all(row.get(k) for k in ("event_id","market_type","selection")):
                raise ValueError("missing identity")
            groups[sport].append(row)
        except (ValueError,TypeError,KeyError,AttributeError,json.JSONDecodeError):
            rejected+=1
    dest=Path(destination)
    dest.mkdir(parents=True,exist_ok=True)
    stamp=source.stem.removeprefix("sharpapi_dk_")
    created=[]
    for sport,rows in sorted(groups.items()):
        target=dest/f"{sport}_{stamp}.jsonl"
        if target.exists():raise FileExistsError(str(target))
        target.write_text("".join(json.dumps(row,sort_keys=True)+"\n" for row in rows),encoding="utf8")
        created.append(str(target))
    return {"created":created,"accepted":sum(map(len,groups.values())),"rejected":rejected,"status":"HOLD","certified_takes":0}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--input",required=True)
    p.add_argument("--output-dir",default="snapshots")
    a=p.parse_args()
    print(json.dumps(convert(a.input,a.output_dir),indent=2))
