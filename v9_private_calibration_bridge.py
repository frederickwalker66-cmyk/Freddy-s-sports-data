"""Private reviewed NBA market calibration bridge, not model release.

The third reviewer must independently review the original model's OOS status,
source provenance and chronological holdout. HMAC verifies receipt integrity
under supplied keys, not reviewer independence or source truth. Never publish
receipts, keys, calibration examples or fitted artifacts to GitHub.
"""
import json
import os
import sqlite3
import stat
from datetime import datetime, timezone
from pathlib import Path

from v9_durable_market_ledger import (
    verified, receipt_hash, market_id, instant, init_market_tables,
    append_forecast, grade_forecast,
)
from challenger_isotonic_recalibration import recalibrate

REVIEW_FLAGS = (
    "independent_outcome_verified", "historical_pregame_features_verified",
    "model_output_before_event_verified", "chronological_holdout",
    "model_training_excludes_holdout", "independent_pregame_receipt_verified",
)
MAX_REVIEWS = 5000


def review_rows(db, reviews, *, forecast_key, outcome_key, review_key, now=None):
    """Bind each separately signed review to immutable forecast and outcome receipts."""
    keys = (forecast_key, outcome_key, review_key)
    if any(not isinstance(k, bytes) or len(k) < 32 for k in keys) or len(set(keys)) != 3:
        raise ValueError("three distinct verifier keys required")
    clock = now or datetime.now(timezone.utc)
    if clock.tzinfo is None or not isinstance(reviews, list) or len(reviews) > MAX_REVIEWS:
        raise ValueError("invalid private review batch")
    rows, seen, excluded = [], set(), {"push_void": 0}
    for envelope in reviews:
        r = verified(envelope, review_key)
        fid = r["forecast_id"]
        if not isinstance(fid, str) or fid in seen:
            raise ValueError("duplicate or invalid reviewed forecast identity")
        seen.add(fid)
        if (r.get("review_type") != "native_challenger_oos_market_review_v1"
                or any(r.get(k) is not True for k in REVIEW_FLAGS)):
            raise ValueError("missing separate OOS review attestations")
        stored = db.execute(
            """SELECT f.evidence_json,f.receipt_sha256,g.grade,g.evidence_json,g.receipt_sha256
               FROM nba_market_forecasts f JOIN nba_market_grades g
               ON f.forecast_id=g.forecast_id WHERE f.forecast_id=?""", (fid,)).fetchone()
        if stored is None:
            raise ValueError("review has no mature graded forecast")
        fjson, fh, grade, gjson, gh = stored
        f, g = json.loads(fjson), json.loads(gjson)
        e, o = verified(f, forecast_key), verified(g, outcome_key)
        if (receipt_hash(f) != fh or receipt_hash(g) != gh or market_id(e) != fid
                or r.get("forecast_receipt_sha256") != fh or r.get("outcome_receipt_sha256") != gh
                or len({e["verifier_id"], o["verifier_id"], r["verifier_id"]}) != 3
                or not instant(o["attested_utc"]) <= instant(r["attested_utc"]) <= clock):
            raise ValueError("review receipt binding or chronology invalid")
        model = e["model_id"]
        if (not model.startswith("challenger-001-")
                or r.get("model_artifact_sha256") != e["model_artifact_sha256"]
                or r.get("probability_source") != "native_challenger_model"):
            raise ValueError("review does not bind native Challenger artifact")
        # Revalidate exact market and recompute grade; do not trust a SQL label.
        with sqlite3.connect(":memory:") as check:
            init_market_tables(check)
            rebuilt = append_forecast(check, f, forecast_key=forecast_key, now=clock)
            recomputed = grade_forecast(check, rebuilt, g, forecast_key=forecast_key,
                                        outcome_key=outcome_key, now=clock)
            if rebuilt != fid or recomputed != grade:
                raise ValueError("stored grade disagrees with reviewed receipts")
        if grade in ("PUSH", "VOID"):
            excluded["push_void"] += 1
            continue
        rows.append({
            "league": "nba", "market_type": e["market"], "selection_key": e["side"],
            "model_version": model, "event_id": e["event_id"],
            "market_identity": {"line": float(e["line"]), "period": e["period"],
                "settlement_rule_id": e["settlement_rule_id"], "stats": e.get("stats", []),
                "player_id": e.get("player_id"), "model_sha256": e["model_artifact_sha256"]},
            "probability_source": "native_challenger_model",
            "model_probability": e["probability"], "settlement": grade,
            "prediction_timestamp_utc": e["forecast_utc"], "event_start_utc": e["event_start_utc"],
            # Use the later separate review timestamp, not an assumed earlier approval.
            "outcome_verified_at_utc": r["attested_utc"],
            "champion_001_modified": False,
            **{k: r[k] for k in REVIEW_FLAGS},
        })
    return rows, excluded


def fit_reviewed_private(db, reviews, *, forecast_key, outcome_key, review_key, now=None):
    clock = now or datetime.now(timezone.utc)
    rows, excluded = review_rows(db, reviews, forecast_key=forecast_key,
                                outcome_key=outcome_key, review_key=review_key, now=clock)
    report, artifacts = recalibrate(rows, as_of=clock)
    report.update(private_signed_review_rows=len(rows), private_review_exclusions=excluded,
                  external_reviewer_independence_certified=False, training_promotion=False,
                  actual_base_model_retrained=False)
    return report, artifacts


def save_private_results(directory, report, artifacts):
    """Only a fresh owner-only directory outside Git; exclusive files, no overwrites."""
    root = Path(directory).expanduser()
    if os.name != "posix" or root.is_symlink() or not root.is_dir():
        raise ValueError("existing private output directory required")
    root = root.resolve()
    if any((p / ".git").exists() for p in (root, *root.parents)):
        raise ValueError("calibration outputs must be outside Git")
    if stat.S_IMODE(root.stat().st_mode) & 0o077 or any(root.iterdir()):
        raise ValueError("output directory must be empty and owner-only")
    payloads = {**artifacts, "report.json": report}
    for name, value in payloads.items():
        if Path(name).name != name or not name.endswith(".json"):
            raise ValueError("invalid private output name")
        fd = os.open(root / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, sort_keys=True, indent=2, allow_nan=False)
            stream.write("\n")
