"""NBA training intake: real original-capture review packets vs separate audited data.

Collects research lineage *only as a manual-review queue*, NEVER converts it
into training rows or retroactively authenticates publication timestamps.
The existing native NBA trainer is invoked only for a DISTINCT explicitly
supplied review-attested training JSONL file, with 200 training/50 later
holdout games required. Even successfully fitted results are UNVERIFIED
research, not original Champion-001, certified forecasts or bet-ready EV.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path

from challenger_nba_probability import (
    train_engine, MIN_TRAIN, MIN_TEST, BLOCKED,
)
from challenger_prospective_outcome_validation import instant
from challenger_sportsdataio_ingestion_trust import reject_untrusted_quantitative_evidence
from challenger_nba_matchup_context import VERSION as CONTEXT_VERSION, derive_matchup_features

RECORD = "challenger_original_bytes_feature_lineage_review_only"
FEATURE_NAMES = (
    "pregame_away_prior_margin_avg",
    "pregame_away_prior_win_rate",
    "pregame_home_prior_margin_avg",
    "pregame_home_prior_win_rate",
)
FILE = "original_bytes_lineage_review.jsonl"
MAX_FILES = 30
MAX_ROWS = 100_000
MAX_FILE_BYTES = 15_000_000


def load_review_packets(root):
    if not root:
        return [], []
    root = Path(root)
    if not root.is_dir() or root.is_symlink():
        raise ValueError("original_review_directory_required")
    files = sorted(root.rglob(FILE))
    if len(files) > MAX_FILES:
        raise ValueError("too_many_original_review_files")
    packets = []
    for file in files:
        if file.is_symlink() or file.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("unsafe_original_review_file")
        if len(packets) >= MAX_ROWS:
            raise ValueError("original_review_row_budget_exceeded")
        for line in file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                if len(packets) >= MAX_ROWS:
                    raise ValueError("original_review_row_budget_exceeded")
                packets.append(json.loads(line))
    return packets, [str(file) for file in files]


def inspect_packet(row, as_of):
    if not isinstance(row, dict) or row.get("record_type") != RECORD:
        raise ValueError("only_original_bytes_lineage_review_packets_allowed")
    if row.get("league") != "nba":
        return None, "not_nba"
    if (row.get("champion_001_modified") is not False
            or row.get("original_bytes_match_same_run_receipt") is not True
            or row.get("same_run_receipt_independently_authenticated") is not False
            or row.get("qualified_for_challenger_training") is not False
            or row.get("certified_prediction") is not False
            or row.get("bet_ready") is not False
            or row.get("model_probability") is not None):
        raise ValueError("upstream_review_packet_improperly_promoted_to_training_or_bet")
    event_id = row.get("event_id")
    if not isinstance(event_id, str) or not event_id.isdecimal():
        return None, "invalid_nba_event_id"
    if not isinstance(row.get("github_run_id_self_reported"), str) or not row["github_run_id_self_reported"].isdigit():
        return None, "missing_original_github_run_reference"
    captured = instant(row.get("snapshot_completed_at_utc"))
    start = instant(row.get("event_start_utc"))
    if not captured < start or captured > as_of:
        return None, "not_valid_original_pregame_capture"
    digest = row.get("source_event_line_sha256")
    if not isinstance(digest, str) or len(digest) != 64 or any(x not in "0123456789abcdef" for x in digest):
        return None, "missing_original_bytes_digest"
    feature = row.get("asof_features_for_manual_review_only")
    fields_present = isinstance(feature, dict) and set(feature) == set(FEATURE_NAMES)
    feature_ok = fields_present and all(
        type(v) in (int, float) and math.isfinite(v) and abs(v) <= 500
        for v in feature.values()
    )
    if feature_ok and any(
            not 0 <= feature[name] <= 1 for name in
            ("pregame_home_prior_win_rate", "pregame_away_prior_win_rate")):
        feature_ok = False
    final = row.get("published_final_only")
    final_ok = False
    if isinstance(final, dict):
        home, away = final.get("home_score"), final.get("away_score")
        if type(home) is int and type(away) is int and 0 <= home <= 999 and 0 <= away <= 999 and home != away:
            observed = instant(final.get("published_at_observation_utc"))
            label = "home" if home > away else "away"
            final_ok = (start < observed <= as_of and final.get("published_result") == label)
    missing = row.get("missing_evidence")
    if not isinstance(missing, list) or any(not isinstance(i, str) for i in missing):
        return None, "invalid_external_evidence_blocker_list"
    return {
        "event_id": event_id,
        "snapshot_completed_at_utc": captured.isoformat(),
        "start_utc": start.isoformat(),
        "source_event_line_sha256": digest,
        "original_run_id_self_reported": row["github_run_id_self_reported"],
        "pregame_four_feature_values_present_research_only": bool(feature_ok),
        "later_espn_published_final_present_research_only": bool(final_ok),
        "manual_review_of_source_and_settlement_required": sorted(set(missing)),
        "training_eligible": False,
    }, None


def audit(packets, now=None, *, qualified_history=None, probability_quality=False, context_version=None):
    clock = now or datetime.now(timezone.utc)
    if not isinstance(clock, datetime) or clock.tzinfo is None:
        raise ValueError("timezone_aware_clock_required")
    clock = clock.astimezone(timezone.utc)
    if not isinstance(packets, list):
        raise ValueError("review_packets_must_be_list")
    accepted = {}
    quarantined_events = set()
    errors = Counter()
    for row in packets:
        try:
            item, why = inspect_packet(row, clock)
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            errors["invalid_or_unsafe_packet_" + str(exc)[:70]] += 1
            continue
        if why:
            if why != "not_nba":
                errors[why] += 1
            continue
        key = item["event_id"]
        if key in quarantined_events:
            errors["previously_conflicted_event_quarantined"] += 1
            continue
        if key in accepted:
            original = accepted[key]
            if (item["snapshot_completed_at_utc"] < original["snapshot_completed_at_utc"]):
                accepted[key] = item
                errors["newer_original_capture_superseded"] += 1
            elif (item["snapshot_completed_at_utc"] == original["snapshot_completed_at_utc"]
                  and item["source_event_line_sha256"] != original["source_event_line_sha256"]):
                accepted.pop(key)
                quarantined_events.add(key)
                errors["conflicting_earliest_capture_quarantined"] += 1
            else:
                errors["duplicate_or_newer_event_snapshot_ignored"] += 1
        else:
            accepted[key] = item
    rows = sorted(accepted.values(), key=lambda x: (x["start_utc"], x["event_id"]))
    ready_to_review = sum(
        r["pregame_four_feature_values_present_research_only"]
        and r["later_espn_published_final_present_research_only"] for r in rows
    )
    report = {
        "version": "v8-nba-original-intake-v1",
        "status": "HOLD_UNQUALIFIED_INDEPENDENT_EVIDENCE",
        "nba_original_review_packet_rows_received": len(packets),
        "nba_unique_original_capture_events": len(rows),
        "nba_manual_review_packets_with_pregame_features_and_published_finals": ready_to_review,
        "excluded_review_packet_reasons": dict(sorted(errors.items())),
        "minimum_qualified_training_games": MIN_TRAIN,
        "minimum_qualified_later_holdout_games": MIN_TEST,
        "independently_qualified_training_games": 0,
        "independently_qualified_holdout_games": 0,
        "additional_independently_qualified_train_games_needed": MIN_TRAIN,
        "additional_independently_qualified_holdout_games_needed": MIN_TEST,
        "external_review_required": [
            "Authenticate original historical publication time for all four pregame features.",
            "Reconcile source to original game identity and independently adjudicated official final.",
            "Approve exact NBA full-game moneyline settlement rules, including overtime.",
            "Provide an externally reviewed, separate, chronological NBA training-history JSONL.",
            "Fit and measure the native model on 200 training/50 disjoint later holdout games.",
            "Independently verify model source, calibration, and executable bookmaker price before releasing picks.",
        ],
        "review_packets_not_trainer_input": True,
        "original_champion_001_modified": False,
        "native_research_training_attempted": qualified_history is not None,
        "native_research_model_fitted": False,
        "native_research_training_report": None,
        "independently_certified_training_examples": 0,
        "certified_champion_001_predictions": 0,
        "certified_challenger_001_predictions": 0,
        "certified_v8_predictions": 0,
        "certified_positive_ev_bets": 0,
        "automated_wagers": 0,
        "bet_ready": False,
        "warning": (
            "Receipt bytes and GitHub-reported capture timestamps are not "
            "independent publication proof. Review packets are never model "
            "training rows. A distinct review-attested file may produce a "
            "research-only model but is not external certification."
        ),
    }
    fitted = None
    if qualified_history is not None:
        if not isinstance(qualified_history, list):
            raise ValueError("distinct_reviewed_training_history_must_be_list")
        native_report, fitted = train_engine(qualified_history, as_of=clock, probability_quality=probability_quality, context_version=context_version)
        report["native_research_training_report"] = native_report
        report["native_research_model_fitted"] = fitted is not None
        report["status"] = ("FITTED_UNVERIFIED_RESEARCH_ONLY"
                            if fitted is not None else "HOLD_NATIVE_TRAINING_BLOCKED")
        report["review_attested_rows_not_independently_authenticated"] = native_report[
            "rows_review_attested_and_settled"]
    return rows, report, fitted



def validate_combo_covariance(features):
    """Require 2 or 3 component means and a finite PSD covariance matrix."""
    means = features["component_distributions"]
    matrix = features["covariance"]
    n = len(means)
    finite = lambda x: type(x) in (int, float) and math.isfinite(x)
    if n not in (2, 3) or any(not finite(x) or x < 0 for x in means):
        raise ValueError("invalid_component_means")
    if len(matrix) != n or any(not isinstance(row, list) or len(row) != n for row in matrix):
        raise ValueError("invalid_covariance_shape")
    if any(not finite(x) or abs(x) > 1e8 for row in matrix for x in row):
        raise ValueError("invalid_covariance_value")
    for i in range(n):
        if matrix[i][i] < 0:
            raise ValueError("negative_variance")
        for j in range(i):
            if not math.isclose(matrix[i][j], matrix[j][i], rel_tol=0, abs_tol=1e-9):
                raise ValueError("asymmetric_covariance")
            if matrix[i][i] * matrix[j][j] < matrix[i][j] ** 2:
                raise ValueError("non_psd_covariance")
    if n == 3:
        a, b, c = matrix[0]
        _, d, e = matrix[1]
        _, _, f = matrix[2]
        if a*d*f + 2*b*c*e - a*e*e - d*c*c - f*b*b < 0:
            raise ValueError("non_psd_covariance")


def market_feature_review(rows, clock, *, prospective=False):
    """Schema screening only; never qualifies records or fits market models."""
    policy = json.loads(Path(__file__).with_name(
        "challenger_market_learning_policy.json").read_text(encoding="utf-8"))
    if policy.get("lane") != "Challenger-001" or policy.get("champion_001_modified") is not False:
        raise ValueError("unsafe_market_policy")
    counts = Counter()
    for row in rows:
        counts["received"] += 1
        try:
            reject_untrusted_quantitative_evidence(row)
            market = row["market"]
            required = policy["markets"][market]
            features = row["features"]
            if row.get("league") != "nba" or not isinstance(features, dict):
                raise ValueError("invalid_market_record")
            snapshot, start = instant(row["snapshot_utc"]), instant(row["start_utc"])
            valid_time = snapshot <= clock < start if prospective else snapshot < start <= clock
            if not valid_time:
                raise ValueError("invalid_pregame_timestamp")
            if row.get("postgame_ticket") is not False:
                raise ValueError("ticket_or_unknown_provenance")
            if any(k not in features for k in required):
                raise ValueError("missing_market_features")
            # Exact allowlist protects every lane from odds, postgame labels and split leakage.
            if set(features) != set(required):
                raise ValueError("unexpected_market_features")
            if "line" in features:
                raise ValueError("line_must_come_from_explicit_market_contract")
            for key in required:
                value = features[key]
                if key in ("component_distributions", "covariance"):
                    if not isinstance(value, list) or not value:
                        raise ValueError("missing_structured_feature")
                elif type(value) not in (int, float) or not math.isfinite(value):
                    raise ValueError("invalid_numeric_feature")
            if market == "total" and (features["pace"] <= 0 or
                    features["offensive_efficiency"] <= 0 or
                    features["defensive_efficiency"] <= 0 or
                    features["scoring_variance"] < 0):
                raise ValueError("invalid_total_feature_range")
            if market in ("player_prop", "player_combo"):
                if not 0 <= features["minutes"] <= 70 or not 0 <= features["usage"] <= 100:
                    raise ValueError("invalid_player_feature_range")
            if market == "player_combo":
                validate_combo_covariance(features)
            if "minutes_mixture" in row:
                if market not in ("player_prop", "player_combo"):
                    raise ValueError("minutes_mixture_wrong_market")
                from challenger_nba_minutes_mixture import minutes_moments
                mean, variance = minutes_moments(row["minutes_mixture"])
                if not math.isclose(row["minutes_mixture"]["competitive_minutes"],
                                    features["minutes"], rel_tol=0, abs_tol=1e-6):
                    raise ValueError("minutes_mixture_baseline_mismatch")
                counts["minutes_mixture_schema_screened"] += 1

            if row.get("context_version") is not None:
                derive_matchup_features(row, market=market)
            counts[market + "_schema_screened"] += 1
        except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
            counts["rejected"] += 1
    return {"status": "HOLD", "counts": dict(counts),
            "independently_qualified": 0, "training_rows_released": 0,
            "champion_001_modified": False,
            "note": "Preliminary schema screening only; structured statistics, source authentication and settlement require separate review."}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--original-review-dir", help="Existing original lineage review GitHub artifacts")
    p.add_argument("--reviewed-history", help="Separate authentic manually reviewed NBA history JSONL, never the automatic queue")
    p.add_argument("--output-dir", default="v8_results/nba_training_intake")
    p.add_argument("--market-review-history", help="Separate market research JSONL; schema screening only")
    p.add_argument("--market-train", action="store_true", help="Fit explicitly supplied review-attested market history, research only")
    p.add_argument("--probability-quality", action="store_true", help="Opt into existing Challenger walk-forward calibrated research fit")
    p.add_argument("--matchup-context", action="store_true", help="Use versioned contextual research rows only")
    p.add_argument("--statshawk-context-capture-root", type=Path, help="Existing review-only source capture archive")
    p.add_argument("--statshawk-context-date")
    p.add_argument("--statshawk-context-event")
    p.add_argument("--statshawk-capture-completed-at", help="Self-reported completion upper bound, not independent proof")
    p.add_argument("--joint-parlay-review", type=Path, help="Explicit matched outcome evidence, research only")
    p.add_argument("--forward-review-dir", type=Path, help="Separate research forecast archive")
    p.add_argument("--capture-market-forecast", type=Path, help="Explicit model and prospective candidate JSON")
    p.add_argument("--reviewed-market-outcomes", type=Path, help="Separate review-attested exact settlement JSONL")
    p.add_argument("--reviewed-closing-quotes", type=Path, help="Review-attested same-contract closing prices JSONL")
    args = p.parse_args(argv)
    if (args.capture_market_forecast or args.reviewed_market_outcomes or args.reviewed_closing_quotes) and not args.forward_review_dir:
        p.error("forward review directory required")

    context_args = (args.statshawk_context_capture_root, args.statshawk_context_date,
                    args.statshawk_context_event, args.statshawk_capture_completed_at)
    if any(context_args) and not all(context_args):
        p.error("all four StatsHawk context capture arguments are required together")
    if args.market_train and not args.market_review_history:
        p.error("--market-train requires --market-review-history")
    packets, paths = load_review_packets(args.original_review_dir)
    qualified = None
    if args.reviewed_history:
        source = Path(args.reviewed_history)
        if not source.is_file() or source.is_symlink() or source.name in (
                FILE, "all_sports_evidence_review_queue.jsonl",
                "historical_published_results.jsonl"):
            raise ValueError("unsafe_or_unreviewed_native_training_file")
        qualified = [json.loads(s) for s in source.read_text(encoding="utf-8").splitlines() if s.strip()]
    context_version = CONTEXT_VERSION if args.matchup_context else None
    rows, report, model = audit(packets, qualified_history=qualified, probability_quality=args.probability_quality, context_version=context_version)
    market_rows = []
    if args.market_review_history:
        source = Path(args.market_review_history)
        if not source.is_file() or source.is_symlink() or source.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("unsafe_market_review_file")
        market_rows = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines() if line.strip()]
    report["market_feature_review"] = market_feature_review(market_rows, datetime.now(timezone.utc))
    if all(context_args):
        from challenger_statshawk_context_review import audit as audit_statshawk_context
        report["statshawk_context_source_review"] = audit_statshawk_context(*context_args)
        # The review packet is only diagnostic: never appended to reviewed histories.
    if args.joint_parlay_review:
        from challenger_joint_parlay_review import review_joint
        source = args.joint_parlay_review
        if not source.is_file() or source.is_symlink() or source.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("unsafe_joint_review_file")
        evidence = json.loads(source.read_text(encoding="utf-8"))
        if instant(evidence["snapshot_utc"]) > datetime.now(timezone.utc):
            raise ValueError("future_joint_review_snapshot")
        report["joint_parlay_review"] = review_joint(evidence["legs"], evidence["matched_history"],
                                                     evidence["snapshot_utc"], quote=evidence.get("quote"))
    if args.forward_review_dir:
        from challenger_market_forward_review import capture, grade
        def read_review_file(source):
            if not source.is_file() or source.is_symlink() or source.stat().st_size > MAX_FILE_BYTES:
                raise ValueError("unsafe_forward_review_input")
            return source.read_text(encoding="utf-8")
        root = args.forward_review_dir
        if root.is_symlink():
            raise ValueError("unsafe_forward_review_directory")
        if args.capture_market_forecast:
            evidence = json.loads(read_review_file(args.capture_market_forecast))
            record = capture(evidence["model"], evidence["candidate"], root)
            report["forward_capture_sha256"] = record["record_sha256"]
        if not root.is_dir():
            raise ValueError("missing_forward_review_directory")
        files = sorted(root.glob("*.json"))
        if len(files) > MAX_ROWS:
            raise ValueError("too_many_forward_records")
        records = [json.loads(read_review_file(file)) for file in files]
        outcomes = [json.loads(line) for line in read_review_file(args.reviewed_market_outcomes).splitlines()
                    if line.strip()] if args.reviewed_market_outcomes else []
        closing_quotes = [json.loads(line) for line in read_review_file(args.reviewed_closing_quotes).splitlines()
                          if line.strip()] if args.reviewed_closing_quotes else []
        report["market_forward_review"] = grade(records, outcomes, closing_quotes=closing_quotes)
        # Forward records and results remain separate from all training input.
    report["market_probability_training"] = {"status": "HOLD", "attempted": args.market_train, "contracts": []}
    market_models = []
    if args.market_train:
        from challenger_market_probability import train_market
        contracts = sorted({(row["market"], row["contract"]) for row in market_rows
                            if isinstance(row, dict) and row.get("market") in
                            ("spread", "total", "player_prop", "player_combo")
                            and isinstance(row.get("contract"), str) and row["contract"].strip()})
        if len(contracts) > 100:
            raise ValueError("market_contract_budget_exceeded")
        for market, contract in contracts:
            result, fitted = train_market(market_rows, market, contract, probability_quality=args.probability_quality, context_version=context_version)
            report["market_probability_training"]["contracts"].append(result)
            if fitted is not None:
                market_models.append(fitted)
        if market_models:
            report["market_probability_training"]["status"] = "FITTED_UNVERIFIED_RESEARCH_ONLY"
    report["original_github_archive_review_files"] = paths
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "NBA_RESEARCH_INTAKE.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out / "nba_original_capture_external_review_worklist.jsonl").write_text(
        "".join(json.dumps(x, sort_keys=True) + "\n" for x in rows), encoding="utf-8")
    if model is not None:
        destination = out / "NBA_UNVERIFIED_RESEARCH_MODEL.json"
        if destination.exists():
            raise FileExistsError("will_not_overwrite_existing_model")
        destination.write_text(json.dumps(model, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if market_models:
        with (out / "NBA_UNVERIFIED_MARKET_MODELS.json").open("x", encoding="utf-8") as stream:
            json.dump(market_models, stream, indent=2, sort_keys=True, allow_nan=False)
    print(json.dumps({
        "status": report["status"],
        "nba_original_events": report["nba_unique_original_capture_events"],
        "nba_packets_ready_for_independent_review":
            report["nba_manual_review_packets_with_pregame_features_and_published_finals"],
        "native_research_model_fitted": report["native_research_model_fitted"],
        "certified_predictions": 0, "certified_positive_ev_bets": 0,
        "output_dir": str(out),
    }, sort_keys=True))


if __name__ == "__main__":
    main()
