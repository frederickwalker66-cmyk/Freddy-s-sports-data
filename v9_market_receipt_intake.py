"""Private, fail-closed intake for signed NBA market evidence.

Run against an operator-controlled PRIVATE copy of the existing durable database.
Never upload this database, receipts, or keys to the public GitHub repository.
External services must supply independently verified receipts; this CLI does not
manufacture receipts or fetch paid data.
"""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import stat

from v9_durable_market_ledger import (
    append_forecast, grade_forecast, init_market_tables, market_counts, instant, verified,
)
from datetime import datetime, timezone

MAX_BYTES = 10_000_000
MAX_ROWS = 5000


def load_rows(path):
    if path is None:
        return []
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("unsafe receipt file")
    rows = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
                if len(rows) > MAX_ROWS:
                    raise ValueError("batch too large")
    return rows


def sync_private(db, forecasts, outcomes, *, forecast_key, outcome_key, now=None):
    """Atomic batch; duplicate identical receipts are idempotent.

    A malformed or conflicting receipt rolls back the batch; missing future or
    unresolved outcome receipts remain pending, never counted as losses.
    """
    if (not isinstance(forecast_key, bytes) or not isinstance(outcome_key, bytes)
            or min(len(forecast_key), len(outcome_key)) < 32 or forecast_key == outcome_key):
        raise ValueError("two distinct external verifier keys required")
    if len(forecasts) > MAX_ROWS or len(outcomes) > MAX_ROWS:
        raise ValueError("batch too large")
    clock = now or datetime.now(timezone.utc)
    if clock.tzinfo is None:
        raise ValueError("aware clock required")
    db.execute("PRAGMA foreign_keys=ON")
    if db.in_transaction:
        raise ValueError("dedicated transaction required")
    db.execute("BEGIN IMMEDIATE")
    try:
        init_market_tables(db)
        before = market_counts(db)
        for receipt in sorted(forecasts, key=lambda r: instant(verified(r, forecast_key)["forecast_utc"])):
            append_forecast(db, receipt, forecast_key=forecast_key, now=clock)
        for receipt in outcomes:
            evidence = verified(receipt, outcome_key)
            grade_forecast(db, evidence["forecast_id"], receipt,
                           forecast_key=forecast_key, outcome_key=outcome_key, now=clock)
        after = market_counts(db)
        from v9_market_scorecard import private_scorecards
        scorecards = private_scorecards(db, forecast_key=forecast_key, outcome_key=outcome_key)
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return {"status": "RESEARCH_ONLY_NOT_CERTIFIED",
            "new_forecasts": sum(after[m]["archived"]-before[m]["archived"] for m in after),
            "new_grades": sum(before[m]["pending"]-after[m]["pending"]+
                              after[m]["archived"]-before[m]["archived"] for m in after),
            "market_counts": after, "research_scorecards": scorecards, "champion_001_modified": False,
            "certified_positive_ev_bets": 0, "wagers_placed": 0}


def private_database(path):
    # Explicit operator-designated private location, outside any Git checkout.
    p = Path(path).expanduser()
    if p.is_symlink() or not p.is_file():
        raise ValueError("existing private database required")
    p = p.resolve()
    for parent in p.parents:
        if (parent / ".git").exists():
            raise ValueError("database must be outside all Git checkouts")
    if os.name != "posix":
        raise ValueError("CLI requires POSIX private file permissions")
    if stat.S_IMODE(p.stat().st_mode) & 0o077:
        raise ValueError("database permissions must be owner-only")
    if stat.S_IMODE(p.parent.stat().st_mode) & 0o077:
        raise ValueError("database directory must be owner-only")
    return p


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-db", required=True)
    parser.add_argument("--forecasts")
    parser.add_argument("--outcomes")
    parser.add_argument("--calibration-reviews", help="Private separately signed OOS review JSONL")
    parser.add_argument("--private-calibration-output", help="Fresh owner-only output directory outside Git")
    args = parser.parse_args()
    if bool(args.calibration_reviews) != bool(args.private_calibration_output):
        parser.error("both private calibration arguments must be supplied together")
    try:
        fk = bytes.fromhex(os.environ.get("FREDDYS_FORECAST_VERIFIER_KEY_HEX", ""))
        ok = bytes.fromhex(os.environ.get("FREDDYS_OUTCOME_VERIFIER_KEY_HEX", ""))
        path = private_database(args.private_db)
        forecasts, outcomes = load_rows(args.forecasts), load_rows(args.outcomes)
        with sqlite3.connect(path, timeout=30) as db:
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("database integrity failure")
            report = sync_private(db, forecasts, outcomes, forecast_key=fk, outcome_key=ok)
            if args.calibration_reviews:
                from v9_private_calibration_bridge import fit_reviewed_private, save_private_results
                rk = bytes.fromhex(os.environ.get("FREDDYS_OOS_REVIEW_VERIFIER_KEY_HEX", ""))
                reviews = load_rows(args.calibration_reviews)
                cal, artifacts = fit_reviewed_private(db, reviews, forecast_key=fk, outcome_key=ok, review_key=rk)
                save_private_results(args.private_calibration_output, cal, artifacts)
                report["private_calibration"] = {"signed_review_rows": cal["private_signed_review_rows"],
                    "research_artifacts_written": len(artifacts), "training_promotion": False,
                    "actual_base_model_retrained": False}
        print(json.dumps(report, sort_keys=True))
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error):
        # Do not emit raw evidence, secrets, or exception details to job logs.
        print(json.dumps({"status": "HOLD_INTAKE_REJECTED_OR_UNCONFIGURED"}))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
