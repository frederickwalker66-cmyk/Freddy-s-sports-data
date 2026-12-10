"""Fit seven separate Challenger game-winner models from reviewed pregame evidence.

NBA uses its existing specialist trainer. Published-score backfills and automated
review queues are NOT eligible. This code never authenticates its own source
receipts, alters Champion-001, trains props or certifies a wager.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
from urllib.parse import urlparse

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from challenger_multisport_native_capture import (CAPTURE_LEAGUES, BINARY,
    MARKETS, SCOPE, SIDES, check_model, digest, predict_game)
from challenger_prospective_outcome_validation import instant

MIN_TRAIN, MIN_HOLDOUT = 200, 50
BASELINE_C = 1.0
C_GRID = (0.25, BASELINE_C, 4.0)
MIN_INNER_TRAIN, MIN_INNER_TEST = 60, 20
MIN_LOG_LOSS_GAIN = 0.002
ROW_TYPE = "challenger_reviewed_pregame_game_evidence_v1"
REQUIRED_REVIEWS = ("independent_feature_asof_review", "independent_outcome_review",
                    "market_settlement_rules_verified")
DISALLOWED_FEATURE_TOKENS = ("odds", "closing", "final", "result", "postgame", "score", "outcome")


def valid_url(s):
    u = urlparse(s) if isinstance(s, str) else None
    return bool(u and u.scheme == "https" and u.hostname and "." in u.hostname)


def valid_hash(s):
    return isinstance(s, str) and re.fullmatch(r"[a-f0-9]{64}", s) is not None


def validate_row(row, now):
    """Manual review attestations are required, but not independent proof."""
    if not isinstance(row, dict) or row.get("record_type") != ROW_TYPE:
        raise ValueError("only_manual_review_evidence_is_accepted")
    league = row.get("league")
    if league not in CAPTURE_LEAGUES or row.get("market_type") != MARKETS[league] or row.get("settlement_scope") != SCOPE[league]:
        raise ValueError("league_or_market_mismatch")
    if not isinstance(row.get("event_id"), str) or not row["event_id"].isdigit():
        raise ValueError("invalid_espn_event_identity")
    if row.get("outcome") not in SIDES[league]:
        raise ValueError("market_outcome_cannot_be_settled")
    if (row.get("qualified_for_challenger_training") is not True
            or row.get("champion_001_modified") is not False
            or any(row.get(flag) is not True for flag in REQUIRED_REVIEWS)
            or any(not valid_hash(row.get(name)) for name in
                   ("feature_snapshot_sha256", "outcome_snapshot_sha256"))
            or any(not valid_url(row.get(name)) for name in
                   ("event_source_url", "feature_source_url", "outcome_source_url"))):
        raise ValueError("independent_review_receipts_or_sources_missing")
    start, snap = instant(row.get("start_utc")), instant(row.get("snapshot_utc"))
    feature_at, observed_outcome = instant(row.get("features_asof_utc")), instant(row.get("outcome_verified_at_utc"))
    if not (feature_at <= snap < start < observed_outcome <= now):
        raise ValueError("future_data_or_unsettled_outcome_leakage")
    features = row.get("features")
    if (not isinstance(features, dict) or not 1 <= len(features) <= 12
            or any(not isinstance(name, str) or not re.fullmatch(r"pregame_[a-z0-9_]+", name)
                   or any(token in name for token in DISALLOWED_FEATURE_TOKENS)
                   for name in features)
            or any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 1e6
                   for v in features.values())):
        raise ValueError("unsafe_or_nonpregame_feature_schema")
    return league


def _fit_variant(rows, names, league, strength):
    """Fit sklearn logistic regression; return scorer-compatible immutable metadata."""
    X = np.array([[float(row["features"][n]) for n in names] for row in rows])
    y = np.array([row["outcome"] for row in rows])
    scaler = StandardScaler().fit(X)
    scaled = scaler.transform(X)
    clf = LogisticRegression(max_iter=1000, solver="lbfgs", C=strength).fit(scaled, y)
    if set(clf.classes_) != set(SIDES[league]):
        raise ValueError("insufficient_outcome_class_coverage")
    model = {"feature_names": names, "feature_means": scaler.mean_.tolist(),
             "feature_stds": scaler.scale_.tolist()}
    if league in BINARY:
        if list(clf.classes_) != ["away", "home"]:
            raise ValueError("unexpected_binary_class_order")
        model["binary_logistic_coefficients"] = [float(clf.intercept_[0])] + clf.coef_[0].tolist()
    else:
        model["three_way_softmax_coefficients"] = {
            str(label): [float(clf.intercept_[i])] + clf.coef_[i].tolist()
            for i, label in enumerate(clf.classes_)}
    return model


def make_fit(rows, names, league, strength=BASELINE_C):
    if type(strength) not in (float, int) or strength not in C_GRID:
        raise ValueError("unsupported_regularization_strength")
    return _fit_variant(rows, names, league, strength)


def metrics(model, rows, league, training):
    classes = SIDES[league]
    label_frequencies = {s: sum(r["outcome"] == s for r in training) / len(training) for s in classes}
    total_brier = total_prior_brier = total_loss = total_prior_loss = 0.0
    for row in rows:
        probs = predict_game(model, league, row["features"])
        label = row["outcome"]
        total_brier += sum((probs[s] - (label == s)) ** 2 for s in classes) / 2
        total_prior_brier += sum((label_frequencies[s] - (label == s)) ** 2 for s in classes) / 2
        total_loss -= math.log(max(probs[label], 1e-12))
        total_prior_loss -= math.log(max(label_frequencies[label], 1e-12))
    count = len(rows)
    return {"games": count, "brier": round(total_brier / count, 6),
            "prior_brier": round(total_prior_brier / count, 6),
            "log_loss": round(total_loss / count, 6),
            "prior_log_loss": round(total_prior_loss / count, 6),
            "brier_improves_prior": total_brier < total_prior_brier,
            "log_loss_improves_prior": total_loss < total_prior_loss}


def choose_strength(training, names, league):
    """Bounded settings search using only settled earlier games within one league."""
    day = lambda r: instant(r["start_utc"]).date()
    days = sorted({day(r) for r in training})
    result = {"protocol": "three_rolling_training_only_blocks_v1",
              "incumbent_C": BASELINE_C, "selected_C": BASELINE_C,
              "candidate_C": list(C_GRID), "folds": [],
              "status": "unchanged_insufficient_training_only_folds"}
    if len(days) < 6:
        return result
    blocks = (len(days)//2, len(days)*2//3, len(days)*5//6, len(days))
    expected = set(SIDES[league])
    for lo, hi in zip(blocks, blocks[1:]):
        active = set(days[lo:hi])
        testing = [r for r in training if day(r) in active]
        if len(testing) < MIN_INNER_TEST or {r["outcome"] for r in testing} != expected:
            continue
        cutoff = min(instant(r["snapshot_utc"]) for r in testing)
        earlier = [r for r in training if day(r) < days[lo]
                   and instant(r["outcome_verified_at_utc"]) <= cutoff]
        if len(earlier) < MIN_INNER_TRAIN or {r["outcome"] for r in earlier} != expected:
            continue
        score = {str(c): metrics(_fit_variant(earlier, names, league, c), testing, league, earlier)
                 for c in C_GRID}
        result["folds"].append({"first_test_day_utc": days[lo].isoformat(),
                                "last_test_day_utc": days[hi-1].isoformat(),
                                "inner_training_games": len(earlier), "inner_test_games": len(testing),
                                "earliest_test_snapshot_utc": cutoff.isoformat(),
                                "latest_training_outcome_utc": max(
                                    instant(r["outcome_verified_at_utc"]) for r in earlier).isoformat(),
                                "scores": score})
    if len(result["folds"]) != 3:
        return result
    result["status"] = "unchanged_no_consistent_training_only_gain"
    contenders = []
    for c in C_GRID:
        if c == BASELINE_C:
            continue
        gain = {k: [f["scores"][str(BASELINE_C)][k] - f["scores"][str(c)][k]
                    for f in result["folds"]] for k in ("brier", "log_loss")}
        if (all(x > 0 for x in gain["log_loss"]) and sum(x > 0 for x in gain["brier"]) >= 2
                and math.fsum(gain["brier"]) > 0
                and math.fsum(gain["log_loss"])/3 >= MIN_LOG_LOSS_GAIN):
            contenders.append((math.fsum(gain["log_loss"]), c))
    if contenders:
        result["selected_C"] = max(contenders)[1]
        result["status"] = "selected_consistent_training_only_gain"
    return result


def train(rows, now=None, min_train=MIN_TRAIN, min_holdout=MIN_HOLDOUT):
    if type(min_train) is not int or type(min_holdout) is not int or min_train < 20 or min_holdout < 10:
        raise ValueError("unsafe_minimums")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("naive_clock")
    now = now.astimezone(timezone.utc)
    by_league, seen = defaultdict(list), set()
    for row in rows:
        league = validate_row(row, now)
        key = (league, row["event_id"])
        if key in seen:
            raise ValueError("duplicate_event_across_evidence")
        seen.add(key)
        by_league[league].append(row)
    artifacts, reports = {}, {}
    for league in sorted(CAPTURE_LEAGUES):
        games = sorted(by_league[league], key=lambda r: (instant(r["start_utc"]), r["event_id"]))
        report = {"games_review_attested": len(games), "status": "blocked_insufficient_evidence"}
        reports[league] = report
        if len(games) < min_train + min_holdout:
            continue
        boundary = instant(games[int(0.8 * len(games))]["start_utc"]).date()
        prior = [r for r in games if instant(r["start_utc"]).date() < boundary]
        holdout = [r for r in games if instant(r["start_utc"]).date() >= boundary]
        earliest_holdout_snapshot = min(instant(r["snapshot_utc"]) for r in holdout)
        training = [r for r in prior if instant(r["outcome_verified_at_utc"]) <= earliest_holdout_snapshot]
        report.update(chronological_train_games=len(training), later_holdout_games=len(holdout),
                      prior_games_not_settled_at_holdout=len(prior)-len(training))
        if (len(training) < min_train or len(holdout) < min_holdout
                or {r["outcome"] for r in training} != set(SIDES[league])
                or {r["outcome"] for r in holdout} != set(SIDES[league])):
            report["status"] = "blocked_split_or_class_coverage"
            continue
        names = sorted(training[0]["features"])
        if any(sorted(r["features"]) != names for r in games):
            report["status"] = "blocked_feature_schema_drift"
            continue
        tuning = choose_strength(training, names, league)
        strength = tuning["selected_C"]
        preliminary = make_fit(training, names, league, strength=strength)
        score = metrics(preliminary, holdout, league, training)
        report["heldout_pre_refit_metrics"] = score
        report["training_only_model_selection"] = tuning
        incumbent = (score if strength == BASELINE_C else
                     metrics(_fit_variant(training, names, league, BASELINE_C), holdout, league, training))
        # A validation failure withholds the candidate. Never use these results
        # to switch to a different setting or fit the holdout.
        regressions = [k for k in ("brier", "log_loss") if score[k] > incumbent[k]]
        report["same_holdout_incumbent_comparison"] = {
            "incumbent": incumbent, "selected": score, "regressed_metrics": regressions,
            "holdout_used_for_setting_selection": False}
        if regressions:
            report["status"] = "blocked_holdout_regression_vs_incumbent"
            continue
        if not score["brier_improves_prior"] or not score["log_loss_improves_prior"]:
            report["status"] = "blocked_no_out_of_sample_improvement"
            continue
        # Preserve the untouched chronological holdout after scoring. Re-fitting
        # on all games would make the saved coefficients different from those
        # evaluated above and contaminate any later holdout-based claim.
        fitted = preliminary
        artifact = {"model_version": f"challenger-001-{league}-native-trained-v1",
                    "league": league, "market_type": MARKETS[league],
                    "settlement_scope": SCOPE[league], "lane": "Challenger-001",
                    "status": "unverified_research_model_not_deployed",
                    "qualified_for_real_money_wagers": False,
                    "calibration_independently_certified": False,
                    "champion_001_modified": False,
                    "chronological_training_rows": len(training),
                    "later_holdout_rows": len(holdout),
                    "historical_source_evidence_sha256": digest(games),
                    "fitted_training_evidence_sha256": digest(training),
                    "untouched_holdout_evidence_sha256": digest(holdout),
                    "fit_partition": "chronological_training_only",
                    "regularization_C": strength,
                    "training_only_model_selection_sha256": digest(tuning),
                    "holdout_excluded_from_coefficients": True,
                    "holdout_start_utc": min(instant(r["start_utc"]) for r in holdout).isoformat(),
                    "trained_at_utc": now.isoformat(), **fitted}
        artifact["artifact_sha256"] = digest(artifact)
        check_model(artifact, league, now)
        artifacts[league] = artifact
        report["status"] = "fitted_research_only_not_certified"
        report["artifact_sha256"] = artifact["artifact_sha256"]
    summary = {"stage": "challenger_multisport_native_research_training",
               "review_attested_records_received": len(rows),
               "trained_research_models": sorted(artifacts), "by_league": reports,
               "independent_source_authentication_performed_by_this_script": False,
               "source_reviews_cannot_self_authenticate": True,
               "holdout_metrics_apply_to_saved_training_only_fit": True,
               "no_holdout_refit": True,
               "player_prop_models_created": 0, "certified_champion_001_predictions": 0,
               "certified_challenger_001_predictions": 0, "certified_positive_ev_bets": 0,
               "bet_ready_selections": 0, "automated_bets_placed": 0,
               "champion_001_modified": False}
    return summary, artifacts


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", default="challenger_reviewed_pregame_games.jsonl")
    parser.add_argument("--output-dir", default="challenger_results/native_model_training")
    parser.add_argument("--allow-missing-evidence", action="store_true")
    args = parser.parse_args(argv)
    path = Path(args.evidence)
    if not path.exists() and not args.allow_missing_evidence:
        raise FileNotFoundError(path)
    rows = ([json.loads(x) for x in path.read_text(encoding="utf8").splitlines() if x.strip()]
            if path.is_file() else [])
    report, models = train(rows)
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        for league, model in models.items():
            destination = out / (league + ".json")
            if destination.exists():
                raise FileExistsError("refusing_to_overwrite_existing_model_artifact")
            destination.write_text(json.dumps(model, indent=2, sort_keys=True) + "\n")
    report["evidence_file_present"] = path.is_file()
    (out / "research_training_report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"models": report["trained_research_models"],
                      "certified_bets": 0, "report": str(out / "research_training_report.json")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
