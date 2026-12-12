"""Private NBA DraftKings historical intake. Research candidates, not qualified rows.
Run locally, never commit or publish the output. Uses DUNKAPI_API_KEY or hidden prompt.
Example: python scripts/dunkapi_nba_history.py --start 2026-10-24 --end 2026-12-07
One day by default is recommended first; 10 credits per uncached date, max 450/run.
"""
import argparse
import datetime as dt
import getpass
import hashlib
import json
import math
import os
from pathlib import Path
import time
import urllib.request
import urllib.error

URL = "https://mcp.dunkapi.com/v1/get_odds"
FIELDS = ("home_ml_close", "away_ml_close", "home_spread_close",
          "spread_home_odds", "spread_away_odds", "total_close", "over_odds", "under_odds")

def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("missing timestamp")
    t = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("missing timezone")
    return t

def candidate(game):
    if game.get("status") != "final" or game.get("season_type") != "regular":
        return None
    try:
        start = timestamp(game["starts_at"])
        if not game.get("game_id"):
            return None
        scores = [game[side]["score"] for side in ("home", "away")]
        if any(type(s) is not int or s < 0 for s in scores) or scores[0] == scores[1]:
            return None
        books = [b for b in game["books"] if str(b.get("provider", "")).strip().lower() == "draftkings"]
        if len(books) != 1:
            return None
        b = books[0]
        if timestamp(b.get("captured_at")) >= start:
            return None
        if any(type(b.get(f)) not in (float, int) or not math.isfinite(b[f]) for f in FIELDS):
            return None
        if any(abs(b[f]) < 100 for f in FIELDS if f not in ("home_spread_close", "total_close")) or b["total_close"] <= 0:
            return None
        return {"game_id": str(game["game_id"]), "starts_at": game["starts_at"],
                "home": game["home"], "away": game["away"],
                "draftkings": b, "qualification": "candidate_only_independent_review_required"}
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
        return None

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start", required=True, type=dt.date.fromisoformat)
    p.add_argument("--end", required=True, type=dt.date.fromisoformat)
    p.add_argument("--collect", action="store_true", help="Authorize up to 10 credits per uncached day")
    args = p.parse_args()
    days = (args.end - args.start).days + 1
    if not 1 <= days <= 45 or args.end >= dt.datetime.now(dt.timezone.utc).date():
        p.error("Choose 1 to 45 historical dates.")
    out = (Path.home() / ".freddys-private" / "dunkapi-nba").resolve()
    if any((x / ".git").exists() for x in (out, *out.parents)):
        p.error("Output must not be inside a Git repository.")
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    dates = [args.start + dt.timedelta(days=i) for i in range(days)]
    missing = sum(not (out / (str(day) + ".json")).exists() for day in dates)
    print(f"Dates: {days}; uncached: {missing}; estimated maximum credits: {missing*10}")
    if not args.collect:
        print("Dry run only. Add --collect after confirming available credits.")
        return
    key = (os.environ.get("DUNKAPI_API_KEY") or getpass.getpass("DunkAPI key: ")).strip() if missing else ""
    if missing and not key:
        p.error("API key missing.")
    candidates, seen, conflicts = {}, set(), set()
    for day in dates:
        path = out / (str(day) + ".json")
        if not path.exists():
            req = urllib.request.Request(URL, data=json.dumps({"date":str(day), "league":"nba"}).encode(),
                                         headers={"Content-Type":"application/json", "x-api-key":key}, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=45) as res:
                    raw = res.read()
                payload = json.loads(raw)
                if not isinstance(payload.get("data", {}).get("games"), list):
                    raise ValueError("unexpected response")
                fd = os.open(str(path)+".tmp", os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(raw)
                os.replace(str(path)+".tmp", path)
                time.sleep(1.2)
            except urllib.error.HTTPError as e:
                print(f"Stopped on {day}: HTTP {e.code}; saved earlier dates; no retries.")
                break
            except (urllib.error.URLError, TimeoutError, ValueError, TypeError, AttributeError):
                print(f"Stopped on {day}: connection or schema error; no retries.")
                break
        raw = path.read_bytes()
        for g in json.loads(raw)["data"]["games"]:
            if not isinstance(g, dict) or g.get("date") != str(day):
                continue
            if g.get("game_id"):
                seen.add(str(g["game_id"]))
            row = candidate(g)
            if row:
                gid = row["game_id"]
                row["source_sha256"] = hashlib.sha256(raw).hexdigest()
                if gid in candidates and candidates[gid] != row:
                    conflicts.add(gid)
                candidates[gid] = row
    rows = sorted((v for k,v in candidates.items() if k not in conflicts), key=lambda r: (timestamp(r["starts_at"]),r["game_id"]))
    dest = out / f"candidates-{args.start}-{args.end}.json"
    fd = os.open(dest, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
    with os.fdopen(fd,"w",encoding="utf-8") as f:
        json.dump(rows, f, indent=2)
    print(json.dumps({"unique_games_observed":len(seen),"timestamped_complete_draftkings_candidates":len(rows),
                      "conflicts_excluded":len(conflicts),"independently_qualified":0,
                      "training_executed":False,"champion_modified":False,"status":"HOLD"},indent=2))
    print("Private candidate file:", dest)

if __name__ == "__main__":
    main()
