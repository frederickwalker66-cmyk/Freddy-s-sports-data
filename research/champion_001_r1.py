"""Champion-001-R1: reconstructed NBA home moneyline research baseline."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path

from challenger_backtest import timestamp
from challenger_nba_probability import digest, train_engine, score_future_event
from challenger_probability_quality import implied

VERSION = "Champion-001-R1"
SAFETY = dict(original_champion_recovered=False, champion_001_modified=False,
              certified_prediction=False, bet_ready=False, wager_stake=0, decision="HOLD")


def runtime_hashes():
    root = Path(__file__).resolve().parents[1]
    files = ("research/champion_001_r1.py", "challenger_backtest.py",
             "challenger_nba_probability.py", "challenger_probability_quality.py",
             "challenger_prospective_outcome_validation.py", "challenger_nba_matchup_context.py",
             "challenger_sportsdataio_ingestion_trust.py")
    return {name: hashlib.sha256((root/name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for name in files}


def build(rows, now):
    """Use only independently reviewed inputs. Never transform review queues into labels."""
    eligible, reasons = [], Counter()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("expected one JSON object per line")
        if (row.get("training_eligible", True) is not True
                or row.get("qualified_for_challenger_backtest") is not True
                or row.get("independent_asof_review") is not True
                or row.get("independent_outcome_review") is not True
                or row.get("context_version") is not None):
            reasons[str(row.get("review_status", "missing_reviews_or_incompatible_schema"))] += 1
            continue
        eligible.append(row)
    report, model = train_engine(eligible, as_of=now, probability_quality=True)
    result = dict(version=VERSION, input_digest=digest(rows), received=len(rows),
                  submitted_for_validation=len(eligible), excluded=dict(reasons),
                  trainer=report, **SAFETY)
    if model is None:
        result["status"] = report["blocker"]
        return result, None
    for fold in report["walk_forward"]["folds"]:
        if timestamp(fold["latest_training_outcome"]) >= timestamp(fold["earliest_snapshot"]):
            raise ValueError("settlement overlaps calibration forecast")
    if any(timestamp(row["outcome_verified_at_utc"]) == timestamp(report["holdout_first_snapshot_utc"])
           and timestamp(row["start_utc"]) < timestamp(model["holdout_start_utc"]) for row in eligible):
        # Older trainer versions may include ties. Refuse if the count includes a tie.
        prior = [r for r in eligible if timestamp(r["start_utc"]).date() <
                 timestamp(model["holdout_start_utc"]).date() and
                 timestamp(r["outcome_verified_at_utc"]) < timestamp(report["holdout_first_snapshot_utc"])]
        if len(prior) != report["chronological_train_games"]:
            raise ValueError("settlement overlaps holdout")
    artifact = dict(version=VERSION, runtime=runtime_hashes(), parent_fit=model, input_digest=result["input_digest"],
                    excluded_event_ids=sorted(r["event_id"] for r in eligible), **SAFETY)
    result.update(status="research_fit_only", baseline_sha256=digest(artifact))
    return result, artifact


def compare(row, now):
    """Starter-kit calculation for an externally supplied NBA home probability."""
    start, snap = timestamp(row["event_start_utc"]), timestamp(row["snapshot_utc"])
    if not now - timedelta(minutes=15) <= snap <= now < start:
        raise ValueError("stale, future or live quote")
    p, version = row["model_probability"], row["model_version"]
    if (not isinstance(version, str) or not version.strip()
            or version.strip().lower() in ("champion-001", VERSION.lower())
            or not str(row.get("event_id") or "").strip()
            or (row.get("sport"), row.get("market"), row.get("selection")) != ("nba","moneyline","home")
            or type(p) not in (float,int) or not math.isfinite(p) or not 0 < p < 1):
        raise ValueError("invalid external forecast or reserved version")
    raw = implied(row["draftkings_odds"])
    result = dict(version=VERSION, source_version=version, event_id=row["event_id"],
                  snapshot_utc=row["snapshot_utc"], event_start_utc=row["event_start_utc"],
                  probability_source="external_unverified", model_probability=p,
                  break_even_probability=raw, probability_edge_vs_raw_implied=p-raw,
                  expected_value_per_dollar=p/raw-1, **SAFETY)
    if "draftkings_away_odds" in row:
        total = raw + implied(row["draftkings_away_odds"])
        result.update(no_vig_home_probability=raw/total, overround=total-1,
                      edge_vs_no_vig=p-raw/total)
    return result


def score(artifact, expected, event, now):
    if artifact.get("version") != VERSION or digest(artifact) != expected:
        raise ValueError("baseline version or external digest mismatch")
    if artifact["runtime"] != runtime_hashes():
        raise ValueError("baseline runtime changed")
    if event["event_id"] in artifact["excluded_event_ids"]:
        raise ValueError("historical event reused")
    for key in ("snapshot_utc", "availability_checked_at_utc"):
        if timestamp(event[key]) < now - timedelta(hours=2):
            raise ValueError("stale event review")
    forecast = score_future_event(artifact["parent_fit"], event, now=now)
    return dict(forecast, stage="reconstructed_nba_research", model_version=VERSION,
                parent_model_version=forecast["model_version"], model_sha256=expected,
                parent_model_sha256=forecast["model_sha256"], **SAFETY)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["build","compare","score"])
    parser.add_argument("input", type=Path)
    parser.add_argument("--artifact", type=Path)
    parser.add_argument("--sha256")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    raw = args.input.read_text(encoding="utf-8-sig")
    if args.mode == "build":
        rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
        report, model = build(rows, now)
        if model is not None and args.artifact:
            with args.artifact.open("x", encoding="utf-8") as f:
                json.dump(model, f, allow_nan=False, sort_keys=True)
    elif args.mode == "compare":
        report = compare(json.loads(raw), now)
    else:
        if not args.artifact or not args.sha256:
            parser.error("score requires --artifact and --sha256")
        report = score(json.loads(args.artifact.read_text(encoding="utf-8")), args.sha256, json.loads(raw), now)
    print(json.dumps(report, sort_keys=True, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
