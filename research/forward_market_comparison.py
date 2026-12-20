"""Compare existing NBA V8 forecasts with two-sided, time-aligned market baselines.

Read-only. Match the exact teams and scheduled tip, take the first complete
post-forecast pregame pair per game, reject ambiguous identities, and never
use a score to choose a quote. These are aggregator prices, not checkout.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from math import log, log1p
from pathlib import Path
from statistics import fmean
import sys

from challenger_moneyline_market_baseline import implied
from research.sharpapi_forward_odds_crosswalk import clock, read_jsonl


def compare(forecasts, pairs, now=None):
    now = now or datetime.now(timezone.utc)
    indexed = defaultdict(list)
    identities = defaultdict(set)
    for p in pairs:
        if (p.get("record_type") != "paired_aggregator_moneyline_market_baseline_research_only"
                or p.get("league") != "nba" or p.get("source") != "sharpapi_rest"
                or p.get("sportsbook_labeled_by_aggregator") != "draftkings"
                or p.get("provider_main_line_flag_for_both") is not True
                or p.get("certified_prediction") is not False or p.get("bet_ready") is not False):
            continue
        try:
            tip, received, home, away = [clock(p[k]) for k in (
                "event_start_utc", "observations_received_by_utc", "home_quote_updated_utc",
                "away_quote_updated_utc")]
            key = p["home_team"], p["away_team"], tip
            provider = p["provider_event_id"]
            if (not all((tip, received, home, away, provider, key[0], key[1])) or key[0] == key[1]
                    or key[:2] != (p["observed_home_selection_text"], p["observed_away_selection_text"])
                    or not max(home, away) <= received < tip
                    or (received-min(home, away)).total_seconds() > 900
                    or abs((home-away).total_seconds()) > 120):
                continue
            h, a = implied(p["home_odds_american"]), implied(p["away_odds_american"])
            if not 1 <= h+a <= 1.30:
                continue
            identities[provider].add(key)
            indexed[key].append((received, min(home, away), provider, h/(h+a)))
        except (ValueError, TypeError, KeyError, OverflowError):
            continue
    ids = Counter(f.get("espn_event_id") for f in forecasts)
    games = Counter((f.get("original_home_team"), f.get("original_away_team"),
                     clock(f.get("original_tipoff_utc"))) for f in forecasts)
    matched, exclusions = [], Counter()
    for f in forecasts:
        eid = f.get("espn_event_id")
        tip, pred, final = [clock(f.get(k)) for k in (
            "original_tipoff_utc", "original_forecast_utc", "published_final_observed_utc")]
        key = f.get("original_home_team"), f.get("original_away_team"), tip
        y = f.get("home_won_published_final_research_only")
        prob = f.get("original_model_home_win_probability")
        hs, vs = f.get("home_score_published"), f.get("away_score_published")
        if (not eid or ids[eid] != 1 or games[key] != 1 or not tip or not pred or pred >= tip
                or f.get("model_version") != "v8-nba-elo-forward-research-v0-fixed-k20-ha60"
                or f.get("certified_prediction") is not False or type(prob) is not float
                or not 0 < prob < 1):
            exclusions["ambiguous_or_invalid_forecast"] += 1
            continue
        if (f.get("grade_status") != "GRADED_ESPN_PUBLISHED_FINAL_RESEARCH_ONLY"
                or not final or not tip < final <= now or type(y) is not int
                or type(hs) is not int or type(vs) is not int or min(hs,vs) <= 0
                or hs == vs or y != int(hs > vs)):
            exclusions["pending_or_invalid_final"] += 1
            continue
        options = [row for row in indexed[key] if row[1] >= pred]
        if not options:
            exclusions["no_eligible_pregame_pair"] += 1
            continue
        first = min(row[0] for row in options)
        prices = {row[3] for row in options if row[0] == first}
        if (len({row[2] for row in options}) != 1 or len(identities[options[0][2]]) != 1
                or len(prices) != 1):
            exclusions["conflict"] += 1
            continue
        matched.append((prob, prices.pop(), y, (first-pred).total_seconds()))
    def losses(idx):
        return dict(brier=round(fmean((r[idx]-r[2])**2 for r in matched), 6),
                    log_loss=round(fmean(-log(r[idx]) if r[2] else -log1p(-r[idx]) for r in matched),6))
    return {"source":"v8_elo_vs_sharpapi_draftkings_label_no_vig_research_only",
            "forecasts":len(forecasts), "games_matched":len(matched), "excluded":dict(exclusions),
            "elo":losses(0) if len(matched)>=50 else None,
            "market":losses(1) if len(matched)>=50 else None,
            "mean_quote_lag_hours":round(fmean(r[3] for r in matched)/3600,2) if matched else None,
            "checkout_verified":False,"certified_bets":0,"training_rows_added":0}


if __name__ == "__main__":
    paths = sorted(Path(sys.argv[2]).rglob("moneyline_market_baselines.jsonl"))
    result = compare(list(read_jsonl(sys.argv[1])), (p for path in paths for p in read_jsonl(path)))
    print(json.dumps(dict(result, archive_files=len(paths)), sort_keys=True))
