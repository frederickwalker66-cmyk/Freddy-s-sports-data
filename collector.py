"""SharpAPI DraftKings pregame odds collector (research only; no model forecasts).

Reference: https://docs.sharpapi.io/en/api-reference/odds/
"""
import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ENDPOINT = "https://api.sharpapi.io/api/v1/odds"
LEAGUES = ("nba", "nfl", "mlb")  # Scheduled baseline: DO NOT silently increase paid calls.
OPTIONAL_LEAGUES = ("ncaaf", "ncaab", "nhl", "mls", "uefa_champions_league")
SUPPORTED_LEAGUES = LEAGUES + OPTIONAL_LEAGUES
# SharpAPI canonical league slugs differ from Freddy's command aliases.
# Always preserve provider ID in the archived quote for provenance.
PROVIDER_LEAGUE_IDS = {
    "mls": "usa_-_major_league_soccer",
    "uefa_champions_league": "uefa_-_champions_league",
}
PROVIDER_TO_MODEL = {v: k for k, v in PROVIDER_LEAGUE_IDS.items()}
MARKETS = ("main", "props")
# Opt-in only. Existing workflow request behavior and quota remain unchanged.
# Provider documents comma-separated market types, period, date_range and
# is_main_line filters: https://docs.sharpapi.io/en/api-reference/odds/
NBA_FULL_GAME_MAIN = ("moneyline", "point_spread", "total_points", "total_game_points")
NBA_FULL_GAME_PROPS = (
    "player_points", "player_rebounds", "player_assists", "player_threes",
    "player_three_pointers", "player_points_rebounds_assists",
    "player_points_rebounds", "player_points_assists", "player_rebounds_assists",
)
NBA_FULL_GAME_FILTERS = {"main": NBA_FULL_GAME_MAIN, "props": NBA_FULL_GAME_PROPS}


def nba_scope_params(market):
    return {"market": ",".join(NBA_FULL_GAME_FILTERS[market]),
            "period": "full_game", "date_range": "today", "is_main_line": "true"}


def nba_scope_reason(quote, market):
    # A request filter is not independent evidence of a returned row's scope.
    if quote.get("market_segment") not in (None, "full_game"):
        return "non_full_game_segment"
    if quote.get("market_type") not in NBA_FULL_GAME_FILTERS[market]:
        return "market_not_in_requested_scope"
    if quote.get("is_main_line") is not True or quote.get("is_alternate_line") is not False:
        return "not_confirmed_main_line"
    if quote.get("is_player_prop") is not (market == "props"):
        return "market_flag_mismatch"
    if quote.get("is_active") is False:
        return "inactive_market"
    if market == "props":
        line = quote.get("line")
        if (quote.get("selection_type") not in ("over", "under") or
                isinstance(line, bool) or not isinstance(line, (float, int)) or not math.isfinite(line)):
            return "not_numeric_over_under"
    return None


def now_utc():
    return datetime.now(timezone.utc)


def parse_time(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("no timestamp")
    value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError("timezone not supplied")
    return value.astimezone(timezone.utc)


def normalize_quote(row, received_at, max_age_seconds=900):
    """Reject in-play, stale, improperly timestamped, non-DraftKings observations."""
    if not isinstance(row, dict):
        return None
    if str(row.get("sportsbook", "")).lower() != "draftkings" or row.get("is_live") is not False:
        return None
    try:
        start = parse_time(row.get("event_start_time"))
        source = parse_time(row.get("timestamp"))
        american = row.get("odds_american")
        if isinstance(american, bool) or not isinstance(american, (int, float)) or abs(american) < 100:
            return None
        # Prematch at the actual time we fetched it, not just at provider timestamp.
        if start <= received_at or source >= start or source > received_at:
            return None
        age_seconds = (received_at - source).total_seconds()
        if age_seconds > max_age_seconds:
            return None
        if not all(row.get(field) is not None for field in ("event_id", "market_type", "selection")):
            return None
    except (ValueError, TypeError, AttributeError, OverflowError):
        return None
    fields = ("id", "sportsbook", "sport", "league", "event_id", "home_team",
              "away_team", "market_type", "selection", "selection_type", "player_name",
              "player_id", "line", "odds_american", "odds_decimal", "is_main_line",
              "is_alternate_line", "is_player_prop", "event_start_time", "timestamp", "is_live")
    quote = {field: row.get(field) for field in fields}
    # Preserve source market period and price-state evidence without inventing
    # a value when the provider did not return it. Price refresh is NOT price change.
    if row.get("market_segment") is not None and not isinstance(row["market_segment"], str):
        return None
    for optional in ("market_segment", "price_updated_at", "is_active", "grouping_key"):
        if optional in row:
            quote[optional] = row[optional]
    raw_league = row.get("league")
    if not isinstance(raw_league, str) or not raw_league.strip():
        return None
    quote["provider_league_id"] = raw_league
    quote["league"] = PROVIDER_TO_MODEL.get(raw_league, raw_league)
    quote.update(record_type="pregame_odds_observation", recorded_at=received_at.isoformat(),
                 source_age_seconds=round(age_seconds, 1),
                 certified_prediction=False, model_probability=None, model_name=None,
                 source="sharpapi_rest")
    return quote


def get_page(key, league, market, cursor=None, max_429_retries=1, *, nba_full_game_only=False):
    """Fetch provider data with a bounded 429 backoff; never reuse failed quotes.

    Push commits do not trigger paid calls; scheduled/manual jobs are serialized
    separately at the workflow level. An exhausted provider quota is NOT a
    successful or empty snapshot. Fail closed without printing credentials.
    """
    params = {"sportsbook": "draftkings", "league": league, "market": market,
              "is_live": "false", "limit": "200"}
    if nba_full_game_only:
        if league != "nba" or market not in NBA_FULL_GAME_FILTERS:
            raise ValueError("full-game scope is NBA only")
        params.update(nba_scope_params(market))
    if cursor:
        params["cursor"] = cursor
    req = Request(ENDPOINT + "?" + urlencode(params),
                  headers={"X-API-Key": key, "Accept": "application/json"})
    for attempt in range(max_429_retries + 1):
        try:
            with urlopen(req, timeout=30) as reply:
                content = json.load(reply)
            break
        except HTTPError as exc:
            # Do not print API keys, request headers, URLs, or response bodies.
            if exc.code != 429:
                raise RuntimeError(f"SharpAPI HTTP {exc.code} for {league}/{market}") from None
            if attempt == max_429_retries:
                raise RuntimeError(f"SharpAPI HTTP 429 for {league}/{market}; rate limit persists") from None
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            try:
                requested_wait = int(retry_after) if retry_after is not None else 60
            except (TypeError, ValueError):
                requested_wait = 60
            if requested_wait > 120:
                raise RuntimeError(f"SharpAPI HTTP 429 for {league}/{market}; deferred by provider") from None
            time.sleep(max(60, requested_wait))
        except (URLError, TimeoutError):
            raise RuntimeError(f"SharpAPI network failure for {league}/{market}") from None
    if not isinstance(content, dict) or not isinstance(content.get("data"), list):
        raise RuntimeError("Unexpected SharpAPI payload schema")
    return content


def collect(key, leagues=LEAGUES, max_pages=4, pause_seconds=5.5, *, nba_full_game_only=False):
    if nba_full_game_only and (tuple(leagues) != ("nba",) or max_pages != 1):
        raise ValueError("NBA full-game scope requires NBA alone and one page per market")
    quotes = []
    seen = set()
    summary = []
    requests = 0
    for league in leagues:
        for market in MARKETS:
            cursor = None
            previous_cursors = set()
            count = 0
            pages = 0
            truncated = False
            scope_rejected = {}
            while pages < max_pages:
                if requests:
                    time.sleep(pause_seconds)  # 12 req/min free-tier ceiling.
                if nba_full_game_only:
                    # At most two requests total, even on HTTP 429. This is not
                    # a claim about provider plan entitlement or actual price.
                    content = get_page(key, league, market, cursor,
                                       max_429_retries=0, nba_full_game_only=True)
                else:
                    content = get_page(
                        key, PROVIDER_LEAGUE_IDS.get(league, league), market, cursor)
                received_at = now_utc()
                requests += 1
                pages += 1
                if not content["data"]:
                    store = content.get("meta", {}).get("store", {})
                    if store.get("reason") in ("warming", "store_empty"):
                        raise RuntimeError(f"SharpAPI store unavailable for {league}/{market}")
                for row in content["data"]:
                    quote = normalize_quote(row, received_at)
                    if quote is None:
                        continue
                    if quote["league"] != league:
                        raise RuntimeError(f"SharpAPI unexpected league in {league}/{market}")
                    if nba_full_game_only:
                        reason = nba_scope_reason(quote, market)
                        if reason:
                            scope_rejected[reason] = scope_rejected.get(reason, 0) + 1
                            continue
                        quote["requested_market_filter"] = nba_scope_params(market)["market"]
                        quote["requested_market_period"] = "full_game"
                    # Provider price IDs may repeat across different selections.
                    # Never remove an over, under, draw or player by ID alone.
                    signature = (
                        quote["league"], quote["event_id"], quote["sportsbook"],
                        quote["market_type"], quote.get("market_segment"), quote["selection_type"],
                        quote["selection"], quote["player_id"],
                        quote["player_name"], quote["line"], quote["timestamp"],
                        quote["odds_american"], quote["id"],
                    )
                    if signature in seen:
                        continue
                    seen.add(signature)
                    quotes.append(quote)
                    count += 1
                pagination = content.get("pagination", {})
                truncated = bool(pagination.get("has_more"))
                if not truncated:
                    break
                new_cursor = pagination.get("next_cursor")
                if not new_cursor or new_cursor in previous_cursors:
                    raise RuntimeError(f"Invalid pagination cursor for {league}/{market}")
                previous_cursors.add(new_cursor)
                cursor = new_cursor
            page_summary = {"league": league, "market": market, "pages": pages,
                            "quotes_recorded": count, "truncated": truncated}
            if nba_full_game_only:
                page_summary.update(request_filters=nba_scope_params(market),
                                    scope_rejections=scope_rejected,
                                    page_complete_under_provider_pagination=not truncated and not scope_rejected)
            summary.append(page_summary)
    return quotes, summary, requests


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", default="snapshots")
    parser.add_argument("--leagues", default="nba,nfl,mlb")
    parser.add_argument("--max-pages", type=int, default=4)
    parser.add_argument("--pause-seconds", type=float, default=5.5)
    parser.add_argument("--nba-full-game-only", action="store_true",
                        help="Opt-in NBA exact full-game main-line groups, one page each; no retries")
    parser.add_argument("--dry-run", action="store_true",
                        help="Validate league/market/request budget without any network calls")
    args = parser.parse_args()
    leagues = tuple(s.strip().lower() for s in args.leagues.split(",") if s.strip())
    if not leagues or any(league not in SUPPORTED_LEAGUES for league in leagues):
        parser.error("Choose one or more of " + ",".join(SUPPORTED_LEAGUES))
    if len(set(leagues)) != len(leagues):
        parser.error("--leagues cannot contain duplicates")
    if not (1 <= args.max_pages <= 40):
        parser.error("--max-pages must be from 1 to 40")
    if args.pause_seconds < 5.5:
        parser.error("--pause-seconds must be >= 5.5 to respect the free-tier rate limit")
    if args.nba_full_game_only and (leagues != ("nba",) or args.max_pages != 1):
        parser.error("--nba-full-game-only requires --leagues nba --max-pages 1")
    estimated_max_calls = len(leagues) * len(MARKETS) * args.max_pages
    if args.dry_run:
        print(json.dumps({
            "dry_run": True, "network_calls": 0, "leagues": list(leagues),
            "markets": list(MARKETS), "max_pages": args.max_pages,
            "max_possible_provider_requests": estimated_max_calls,
            "ncaaf_opted_in": "ncaaf" in leagues,
            "optional_leagues_selected": [x for x in leagues if x in OPTIONAL_LEAGUES],
            "provider_league_filters": {
                x: PROVIDER_LEAGUE_IDS.get(x, x) for x in leagues
            },
            "nba_full_game_only": args.nba_full_game_only,
            "request_filters": {m: nba_scope_params(m) for m in MARKETS} if args.nba_full_game_only else {},
            "certified_bets": 0, "stake_usd": 0,
            "warning": "Request budget is an upper bound; paid/plan quota not verified."
        }, indent=2))
        return 0
    key = os.environ.get("SHARPAPI_KEY")
    if not key:
        print("Missing SHARPAPI_KEY. Store it in GitHub Actions repository secrets.", file=sys.stderr)
        return 2
    start = now_utc()
    try:
        odds, pages, api_calls = collect(key, leagues, args.max_pages, args.pause_seconds,
                                         nba_full_game_only=args.nba_full_game_only)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    output = Path(args.output_dir)
    output.mkdir(exist_ok=True, parents=True)
    stamp = start.strftime("%Y%m%dT%H%M%SZ")
    filename = f"sharpapi_dk_{stamp}.jsonl"
    with (output / filename).open("w", encoding="utf8") as handle:
        for quote in odds:
            handle.write(json.dumps(quote, sort_keys=True, separators=(",", ":")) + "\n")
    status = {"collector": "sharpapi_draftkings_pregame", "started_at": start.isoformat(),
              "finished_at": now_utc().isoformat(), "api_calls": api_calls,
              "pregame_odds_quotes": len(odds), "certified_champion_001_picks": 0,
              "champion_001_modified": False, "pages": pages, "file": filename,
              "note": "These are sportsbook quotes, not model probabilities, picks, or validated EV."}
    (output / f"sharpapi_dk_{stamp}.summary.json").write_text(
        json.dumps(status, indent=2) + "\n", encoding="utf8")
    print(json.dumps(status, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
