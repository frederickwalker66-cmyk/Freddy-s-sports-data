"""Strict research-only collector archive contract. No inference of absent live state."""
import math
from datetime import datetime, timezone

SPORTS=("nba","nfl","nhl","mlb","ncaaf","ncaab","mls","uefa_champions_league")

def parse_utc(value):
    if not isinstance(value,str): raise ValueError("missing timestamp")
    instant=datetime.fromisoformat(value.replace("Z","+00:00"))
    if instant.tzinfo is None: raise ValueError("timezone required")
    return instant.astimezone(timezone.utc)

def validate(row, sport=None):
    if not isinstance(row,dict) or row.get("record_type")!="pregame_odds_observation":
        raise ValueError("not an odds observation")
    league=row.get("league")
    if league not in SPORTS or (sport is not None and league!=sport):
        raise ValueError("wrong league")
    book=row.get("sportsbook")
    if not isinstance(book,str) or book.casefold()!="draftkings" or row.get("source")!="sharpapi_rest":
        raise ValueError("unverified source")
    if row.get("is_live") is not False:
        raise ValueError("explicit non-live source flag absent or not false")
    if row.get("certified_prediction") is not False or row.get("model_probability") is not None:
        raise ValueError("unexpected forecast")
    source,received,start=(parse_utc(row.get(key)) for key in ("timestamp","recorded_at","event_start_time"))
    if not source<=received<start or (received-source).total_seconds()>900 or (start-source).total_seconds()>7*86400:
        raise ValueError("stale or post-start capture")
    price=row.get("odds_american")
    if isinstance(price,bool) or not isinstance(price,(float,int)) or not math.isfinite(price) or abs(price)<100:
        raise ValueError("invalid price")
    if not all(row.get(key) for key in ("event_id","market_type","selection")):
        raise ValueError("missing identity")
    return league
