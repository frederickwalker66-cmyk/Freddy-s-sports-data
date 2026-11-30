"""Historical ESPN NBA event identity audit; research only, never price certification."""
import argparse
import json
from collections import Counter
from datetime import timedelta
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

ENDPOINT = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"

def utc(value):
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return d.astimezone(timezone.utc) if d.tzinfo else None
    except (ValueError, TypeError):
        return None

def verify(report, fetch):
    matches = report.get("matches", [])
    dates = sorted({d.isoformat() for r in matches if (tip := utc(r.get("tipoff_utc"))) for d in (tip.date(), (tip - timedelta(days=1)).date())})
    games = {}
    source_errors = {}
    for date in dates:
        try:
            payload, observed = fetch(date)
            if not utc(observed):
                raise ValueError("missing source observation timestamp")
            events = payload.get("events", [])
            if not isinstance(events, list):
                raise ValueError("invalid ESPN event list")
            games[date] = (events, observed)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            source_errors[date] = type(exc).__name__
    verified = 0
    results = []
    reasons = Counter()
    for original in matches:
        r = dict(original)
        tip = utc(r.get("tipoff_utc"))
        hits = {}
        event_id_seen = False
        if tip:
            for date in (tip.date(), (tip - timedelta(days=1)).date()):
                for e in games.get(date.isoformat(), ([], None))[0]:
                    if str(e.get("id")) != str(r.get("espn_event_id")):
                        continue
                    event_id_seen = True
                    for c in e.get("competitions", []):
                        participants = {x.get("homeAway"): x.get("team", {}).get("displayName")
                                        for x in c.get("competitors", [])}
                        start = utc(c.get("date") or e.get("date"))
                        if (participants.get("home") == r.get("home_team")
                                and participants.get("away") == r.get("away_team")
                                and start == tip):
                            hits[str(e.get("id"))] = (date.isoformat(), games[date.isoformat()][1])
        ok = len(hits) == 1
        verified += int(ok)
        if ok:
            reason = "verified_exact_identity"
        elif not tip:
            reason = "invalid_tipoff"
        elif all(date.isoformat() in source_errors for date in (tip.date(), (tip - timedelta(days=1)).date())):
            reason = "source_unavailable"
        elif event_id_seen:
            reason = "event_id_found_but_team_or_tipoff_mismatch"
        else:
            reason = "event_id_not_found_in_date_windows"
        reasons[reason] += 1
        r["historical_espn_identity_verified"] = ok
        r["historical_espn_reason"] = reason
        r["historical_espn_observed_at_utc"] = next(iter(hits.values()))[1] if ok else None
        r["historical_espn_source_url"] = ENDPOINT + "?dates=" + next(iter(hits.values()))[0].replace("-", "") if ok else None
        r["sportsbook_price_executable_verified"] = False
        r["certified_ev_eligible"] = False
        r["decision"] = "HOLD_PRICE_UNVERIFIED" if ok else "HOLD_IDENTITY_UNVERIFIED"
        results.append(r)
    return {"classification": "HISTORICAL_ESPN_RESEARCH_ONLY", "candidate_rows": len(results),
            "historical_espn_verified_rows": verified, "reason_counts": dict(reasons),
            "source_errors_by_date": source_errors, "verified_executable_prices": 0,
            "certified_bets": 0, "champion_001_modified": False, "decision": "HOLD",
            "matches": results}

def fetch_espn(date):
    url = ENDPOINT + "?dates=" + date.replace("-", "")
    with urlopen(Request(url, headers={"User-Agent": "FreddysPicksResearch/1.0"}), timeout=12) as response:
        data = json.load(response)
        observed = datetime.now(timezone.utc).isoformat()
    return data, observed

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--candidates", required=True)
    p.add_argument("--output", required=True)
    a = p.parse_args()
    result = verify(json.loads(Path(a.candidates).read_text()), fetch_espn)
    target = Path(a.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k:v for k,v in result.items() if k != "matches"}, sort_keys=True))

if __name__ == "__main__":
    main()
