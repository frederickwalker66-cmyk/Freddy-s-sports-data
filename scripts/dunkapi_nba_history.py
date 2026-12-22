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
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
MAX_RESPONSE_BYTES = 8_000_000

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

def pregame_reference(game, observed_at, max_age_minutes=120):
    """Fresh pregame reference, never a forecast or certified checkout."""
    try:
        if game.get("status") != "scheduled" or game.get("season_type") != "regular":
            return None
        start, observed = timestamp(game["starts_at"]), timestamp(observed_at)
        if not observed < start or game.get("date") != start.astimezone(ET).date().isoformat():
            return None
        gid = game["game_id"]
        if not isinstance(gid, (str, int)) or isinstance(gid, bool) or not str(gid).strip():
            return None
        teams = []
        for side in ("home", "away"):
            team = game[side]
            tid, abbr = team["team_id"], team["abbrev"]
            if not isinstance(tid, (str, int)) or isinstance(tid, bool) or not str(tid).strip():
                return None
            if not isinstance(abbr, str) or not abbr.strip():
                return None
            teams.append({"team_id": str(tid), "abbrev": abbr.strip()})
        if teams[0]["team_id"] == teams[1]["team_id"] or teams[0]["abbrev"] == teams[1]["abbrev"]:
            return None
        books = [b for b in game["books"] if str(b.get("provider", "")).strip().lower() == "draftkings"]
        if len(books) != 1:
            return None
        b = books[0]
        captured = timestamp(b.get("captured_at"))
        if not captured <= observed or not captured < start:
            return None
        if (observed - captured).total_seconds() > 60 * max_age_minutes:
            return None
        if any(type(b.get(f)) not in (int, float) or not math.isfinite(b[f]) for f in FIELDS):
            return None
        if any(abs(b[f]) < 100 for f in FIELDS if f not in ("home_spread_close", "total_close")) or b["total_close"] <= 0:
            return None
        return {
            "game_id": str(gid), "league": "nba", "source": "DunkAPI",
            "source_market": "DraftKings_attributed_reference",
            "starts_at": start.isoformat(), "captured_at": captured.isoformat(),
            "observed_at": observed.isoformat(), "home": teams[0], "away": teams[1],
            "market": {f: b[f] for f in FIELDS}, "model_probability": None,
            "checkout_verified": False, "training_qualified": False,
            "qualification": "reference_only", "shadow_stake": 0,
        }
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
        return None


def inspect_day(payload, day, observed_at, mode):
    """Deduplicate strictly dated candidates; conflicting or invalid IDs are excluded."""
    if mode not in ("historical", "pregame"):
        raise ValueError("invalid mode")
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
        raise ValueError("unexpected REST envelope")
    games = payload["data"].get("games")
    if not isinstance(games, list):
        raise ValueError("missing games")
    if payload["data"].get("next_offset") is not None:
        raise ValueError("incomplete paginated response; no extra requests")
    rows, seen, conflicts, invalid = {}, set(), set(), set()
    dated = 0
    for game in games:
        if not isinstance(game, dict) or game.get("date") != day:
            continue
        dated += 1
        gid = game.get("game_id")
        if not isinstance(gid, (str, int)) or isinstance(gid, bool) or not str(gid).strip():
            continue
        gid = str(gid)
        seen.add(gid)
        row = pregame_reference(game, observed_at) if mode == "pregame" else candidate(game)
        if row is None:
            invalid.add(gid)
            continue
        if gid in rows and rows[gid] != row:
            conflicts.add(gid)
        rows[gid] = row
    accepted = [rows[k] for k in sorted(rows) if k not in conflicts | invalid]
    report = {"date": day, "mode": mode, "source": "DunkAPI",
              "games_returned_for_date": dated, "unique_game_ids": len(seen),
              "candidate_unique_ids": len(accepted), "conflicts_excluded": len(conflicts),
              "independently_qualified": 0, "certified_predictions": 0,
              "checkout_verified": False, "training_executed": False,
              "champion_modified": False, "shadow_stake": 0, "status": "HOLD"}
    return accepted, report


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch_day(day, key):
    """One request only; no retries, redirects, or public raw export."""
    req = urllib.request.Request(URL,
        data=json.dumps({"date": day, "league": "nba"}).encode(),
        headers={"Content-Type": "application/json", "x-api-key": key}, method="POST")
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=45) as res:
        raw = res.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("response too large")
    payload = json.loads(raw)
    if not isinstance(payload.get("data", {}).get("games"), list):
        raise ValueError("unexpected response")
    return raw, payload


def capture_pregame(day, key, out):
    raw, payload = fetch_day(day, key)
    now = dt.datetime.now(dt.timezone.utc)
    rows, report = inspect_day(payload, day, now.isoformat(), "pregame")
    private = out / "pregame"
    private.mkdir(mode=0o700, parents=True, exist_ok=True)
    if private.is_symlink() or not private.resolve().is_relative_to(out):
        raise ValueError("unsafe output directory")
    stamp = now.strftime("%Y%m%dT%H%M%S%fZ")
    for row in rows:
        row["source_sha256"] = hashlib.sha256(raw).hexdigest()
    for suffix, content in (("raw", raw), ("reference", json.dumps(rows, indent=2).encode())):
        target = private / f"{stamp}-{suffix}.json"
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(content)
    print(json.dumps(report, indent=2))
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start", required=True, type=dt.date.fromisoformat)
    p.add_argument("--end", required=True, type=dt.date.fromisoformat)
    p.add_argument("--collect", action="store_true", help="Authorize up to 10 credits per uncached day")
    p.add_argument("--pregame", action="store_true", help="One current ET day; private reference only")
    args = p.parse_args()
    days = (args.end - args.start).days + 1
    today = dt.datetime.now(ET).date()
    if args.pregame:
        if args.start != today or args.end != today:
            p.error("--pregame requires start and end equal to today in Eastern time.")
    elif not 1 <= days <= 45 or args.end >= today:
        p.error("Choose 1 to 45 historical dates.")
    out = (Path.home() / ".freddys-private" / "dunkapi-nba").resolve()
    if any((x / ".git").exists() for x in (out, *out.parents)):
        p.error("Output must not be inside a Git repository.")
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.pregame:
        print("One current-date request, up to 10 credits. Confirm available credits first.")
        if not args.collect:
            print("Dry run only. No provider request.")
            return
        key = (os.environ.get("DUNKAPI_API_KEY") or getpass.getpass("DunkAPI key: ")).strip()
        if not key:
            p.error("API key missing.")
        try:
            capture_pregame(str(today), key, out)
        except urllib.error.HTTPError as exc:
            raise SystemExit(f"HOLD: provider HTTP {exc.code}; no retry") from None
        except (OSError, ValueError, TypeError, AttributeError):
            raise SystemExit("HOLD: connection, storage, or schema error; no retry") from None
        return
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
            try:
                raw, payload = fetch_day(str(day), key)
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
