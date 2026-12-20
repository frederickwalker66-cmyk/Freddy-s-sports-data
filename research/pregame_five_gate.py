"""One-command five-gate pregame audit for all sports, fail-closed.

Usage: python -m research.pregame_five_gate --input snapshot.json --output preflight.json
Input is a research snapshot, never authenticated by mere JSON assertions.
"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from research.sharp_edge_source_contract import validate_pair
from research.sharp_edge_decision_labels import classify
from research.nba_prop_workload import workload_blockers
from research.universal_sharp_edge_board import break_even_percent


def run(snapshot, now=None, *, verified_player_forms=None, credentials=None):
    now = now or datetime.now(timezone.utc)
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("selections"), list):
        raise ValueError("Expected selections list")
    rows = []
    for item in snapshot["selections"]:
        if not isinstance(item, dict):
            raise ValueError("Each selection must be an object")
        quote = item.get("quote") or {}
        if not isinstance(quote, dict):
            raise ValueError("Expected a quote object")
        forecast = item.get("forecast") or {}
        contract = validate_pair(quote, forecast, now=now)
        injury = item.get("injury_and_roster_evidence")
        # Caller-supplied injury evidence is not independently verified.
        checks = {
            "1_current_sportsbook_quote": "SCHEMA_OK_AUTHENTICATION_PENDING" if contract["ready_for_authentication"] else "HOLD",
            "2_roster_injury_starters": "HOLD_UNAUTHENTICATED" if injury else "HOLD_MISSING",
            "3_native_champion_forecast": "HOLD_UNAUTHENTICATED",
            "4_verified_ev": "HOLD_PENDING_AUTHENTICATED_PROBABILITY",
            "5_final_pregame_recheck": "HOLD_PENDING_TRUSTED_REFRESH",
        }
        sport = item.get("sport") or item.get("league") or snapshot.get("sport")
        market = str(quote.get("market") or item.get("market") or "").lower()
        blockers = []
        if str(sport).lower() in ("nba", "run_nba", "run_nba_best_bets") and (
                market.startswith("player_") or item.get("is_player_prop") is True
                or item.get("person_id") or quote.get("person_id")
                or market in ("points", "rebounds", "assists", "threes", "pra", "pr",
                              "pa", "ra", "double_double", "points_rebounds")):
            # The quote fixes the game and the cutoff. Snapshot JSON may
            # never supply its own independently verified history mapping.
            candidate = dict(item, event_id=quote.get("event_id"),
                             person_id=quote.get("person_id", item.get("person_id")),
                             start_utc=quote.get("event_start_at"),
                             snapshot_utc=quote.get("observed_at"))
            blockers = workload_blockers(candidate, verified_player_forms, now=now)
            if blockers:
                checks["2_roster_injury_starters"] = "HOLD_NBA_WORKLOAD"
        odds = quote.get("american_odds")
        selection = item.get("selection") or quote.get("selection_id")
        league = str(sport).lower()
        if league in ("run_nfl", "run_nfl_props_edge"):
            league = "nfl"
        verdict = classify({
            "decision": "PASS" if item.get("decision") == "PASS" else "HOLD",
            "sport": league, "selection": selection, "market_id": market,
            "event_id": quote.get("event_id"), "selection_id": quote.get("selection_id"),
            "quote_id": quote.get("provider_record_id"), "quote_utc": quote.get("observed_at"),
            "event_start_utc": quote.get("event_start_at"), "person_id": quote.get("person_id"),
            "sportsbook": quote.get("sportsbook"), "american_odds": odds,
            "line": quote.get("line"), "side": quote.get("side"),
            "signed_candidate": item.get("signed_candidate"),
        }, credentials=credentials, now=now)
        verified = verdict["decision"] == "TAKE"
        if verified:
            # The signed checkout, release and model supply roster, forecast,
            # EV and timestamp evidence. Never mix in the unsigned forecast.
            checks = dict.fromkeys(checks, "INDEPENDENT_RECEIPT_VERIFIED")
        rows.append({
            "sport": sport,
            "workload_blockers": blockers,
            "selection": selection,
            "sportsbook": quote.get("sportsbook"),
            "american_odds": odds if type(odds) is int else None,
            "break_even_probability_percent": break_even_percent(odds),
            "champion_001_probability_percent": None,
            "verified_ev_percent": None,
            **verdict,
            "gates": checks,
            "source_issues": [] if verified else contract["issues"],
            "certification": "VERIFIED_INDEPENDENT_RECEIPT" if verified else "NOT_AUTHENTICATED",
        })
    counts = {d: sum(row["decision"] == d for row in rows) for d in ("TAKE", "HOLD", "PASS")}
    return {
        "status": ("INDEPENDENT_RECEIPTS_VERIFIED" if counts["TAKE"] else
                   "HOLD_UNTIL_TRUSTED_FEEDS_AND_MODEL_RECEIPTS"),
        "evaluated_at": now.isoformat(),
        "requested_sport": snapshot.get("sport", "all"),
        "counts": counts,
        "rows": rows,
        "warning": "Untrusted snapshot values and flags cannot certify wagers. No bets placed.",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    snapshot = json.loads(Path(args.input).read_text(encoding="utf-8"))
    result = run(snapshot, credentials={
        "model_key": os.getenv("SHARP_MODEL_ATTESTATION_KEY"),
        "odds_key": os.getenv("SHARP_ODDS_ATTESTATION_KEY"),
        "release_key": os.getenv("SHARP_RELEASE_ATTESTATION_KEY"),
        "approved_model_versions": tuple(v.strip() for v in
            os.getenv("SHARP_APPROVED_MODEL_VERSIONS", "").split(",") if v.strip()),
    })
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "counts": result["counts"], "output": str(output)}))


if __name__ == "__main__":
    main()
