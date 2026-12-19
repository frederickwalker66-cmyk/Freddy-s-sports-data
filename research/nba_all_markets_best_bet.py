"""Permanent NBA all-market Best Bet board; no fabricated model signals."""
from datetime import datetime, timezone
from math import isfinite
import json


MARKETS = ("moneyline","spread","game_total_over","game_total_under",
           "player_points_over","player_points_under","player_rebounds_over",
           "player_rebounds_under","player_assists_over","player_assists_under",
           "player_threes_over","player_threes_under","player_pra_over",
           "player_pra_under","player_pr_over","player_pr_under",
           "player_pa_over","player_pa_under","player_ra_over","player_ra_under")

def evaluate(markets, *, champion_verified=False, draftkings_verified=False,
             odds_integrity_verified=False, calibration_verified=False,
             verified_player_forms=None, now=None):
    """Rank only verified prices and forecasts, with separate NBA workload evidence."""
    now = now or datetime.now(timezone.utc)
    certified = all(flag is True for flag in (
        champion_verified, draftkings_verified, odds_integrity_verified, calibration_verified))
    out = []
    for item in markets:
        market = item.get("market", "")
        p = item.get("champion_probability")
        decimal = item.get("decimal_odds")
        receipts = item.get("receipts")
        blockers = []
        if market in MARKETS and market.startswith("player_"):
            from research.nba_prop_workload import workload_blockers
            blockers = workload_blockers(item, verified_player_forms, now=now)
        valid = (certified and market in MARKETS and not blockers
                 and type(p) in (float, int) and 0 < p < 1
                 and type(decimal) in (float, int) and decimal > 1 and isfinite(decimal)
                 and isinstance(receipts, dict)
                 and all(isinstance(receipts.get(k), str) and receipts[k].strip()
                         for k in ("model", "odds", "timestamp", "roster", "injury")))
        ev = round(p * decimal - 1, 6) if valid else None
        if not valid:
            decision = "HOLD"
            reason = blockers[0] if blockers else "UNVERIFIED_SOURCE_OR_MODEL"
        elif ev > 0:
            decision, reason = "TAKE", "VERIFIED_POSITIVE_EV"
        else:
            decision, reason = "PASS", "VERIFIED_NONPOSITIVE_EV"
        out.append({"selection": item.get("selection", ""), "market": market,
                    "decision": decision, "expected_value": ev,
                    "champion_probability": p if valid else None,
                    "workload_blockers": blockers, "reason": reason})
    takes=sorted((x for x in out if x["decision"]=="TAKE"),
                 key=lambda x:x["expected_value"],reverse=True)
    return {"generated_at_utc":now.isoformat(),
            "best_bet":takes[0] if takes else None,
            "best_bet_status":"TAKE" if takes else "HOLD_NO_CERTIFIED_BEST_BET",
            "categories":list(MARKETS),"markets":out,
            "take_count":len(takes),
            "pass_count":sum(x["decision"]=="PASS" for x in out),
            "hold_count":sum(x["decision"]=="HOLD" for x in out)}

if __name__=="__main__":
    print(json.dumps(evaluate([]),sort_keys=True))
