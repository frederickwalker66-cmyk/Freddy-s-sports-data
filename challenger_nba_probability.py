"""Reproducible Challenger-001 NBA moneyline research probability engine.

This does not train from odds, infer historical as-of proof from a URL, modify
Champion-001, certify shadow bets, provide player props, or place wagers.
Historical review flags and hashes are attestations, NOT independent proof.
"""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import re

from challenger_backtest import sigmoid, source_url, timestamp, validate_record
from challenger_sportsdataio_ingestion_trust import reject_untrusted_quantitative_evidence
from challenger_nba_matchup_context import VERSION as CONTEXT_VERSION, derive_matchup_features
from challenger_nba_travel_context import VERSION as TRAVEL_VERSION, derive_travel_features
from challenger_probability_quality import (VERSION as QUALITY_VERSION, walk_forward,
    holdout_calibration, calibrate, market_comparison)

VERSION = "challenger-001-nba-home-moneyline-v1"
MIN_TRAIN = 200
MIN_TEST = 50
BLOCKED = "blocked_no_qualified_nba_training_data"
BASELINE_RIDGE = 0.10
RIDGE_GRID = (0.03, BASELINE_RIDGE, 0.40)
MIN_INNER_TRAIN = 60
MIN_INNER_VALIDATION = 20
MIN_LOG_LOSS_GAIN = 0.002


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(obj):
    return hashlib.sha256(canonical(obj).encode("utf-8")).hexdigest()


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat()


def valid_digest(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def qualified_history(row):
    """A recorded review is required, but cannot authenticate itself."""
    reject_untrusted_quantitative_evidence(row)
    validate_record(row)
    # Free-trial SportsDataIO numerical inputs are never eligible for this
    # hybrid research lane, even if a review flag was set elsewhere.
    # Source URLs and provider labels are only screening metadata, not proof.
    from urllib.parse import urlparse
    for key in ("event_source_url", "outcome_source_url", "feature_source_url"):
        host = (urlparse(row[key]).hostname or "").lower().rstrip(".")
        if host == "sportsdata.io" or host.endswith(".sportsdata.io") or host == "sportsdataio.com" or host.endswith(".sportsdataio.com"):
            raise ValueError("SportsDataIO historical evidence quarantined")
    for key in ("source", "provider", "feature_provider", "outcome_provider", "odds_provider", "data_provider"):
        label = re.sub(r"[^a-z0-9]", "", str(row.get(key, "")).lower())
        if "sportsdataio" in label:
            raise ValueError("SportsDataIO provider evidence quarantined")
    if row.get("league") != "nba" or row["selection_type"] != "home":
        raise ValueError("NBA HOME moneyline perspective only")
    if (row.get("qualified_for_challenger_backtest") is not True
            or row.get("independent_asof_review") is not True
            or row.get("independent_outcome_review") is not True
            or not valid_digest(row.get("feature_snapshot_sha256"))
            or not valid_digest(row.get("outcome_snapshot_sha256"))):
        raise ValueError("qualified historical source-review evidence missing")
    return row


def _ridge_fit(rows, names, ridge):
    """Ridge logistic fit; scaling and prior rate use training rows only."""
    if not rows or sorted(rows[0]["features"]) != names:
        raise ValueError("empty or inconsistent training features")
    n = len(rows)
    means = [sum(row["features"][name] for row in rows) / n for name in names]
    stds = [
        max((sum((row["features"][name] - mean) ** 2
                 for row in rows) / n) ** 0.5, 1e-9)
        for name, mean in zip(names, means)
    ]
    xx = [[(row["features"][name] - mean) / std
           for name, mean, std in zip(names, means, stds)]
          for row in rows]
    yy = [row["outcome"] for row in rows]
    rate = min(0.999, max(0.001, sum(yy) / n))
    weights = [math.log(rate / (1 - rate))] + [0.0] * len(names)
    for _ in range(500):
        grads = [0.0] * len(weights)
        for features, label in zip(xx, yy):
            prediction = sigmoid(weights[0] + sum(
                v * w for v, w in zip(features, weights[1:])))
            err = prediction - label
            grads[0] += err
            for index, feature in enumerate(features, 1):
                grads[index] += err * feature
        weights[0] -= 0.09 * grads[0] / n
        for index in range(1, len(weights)):
            weights[index] -= 0.09 * (grads[index] / n + ridge * weights[index])
    return {
        "features": names,
        "means": means,
        "standard_deviations": stds,
        "coefficients": weights,
        "training_home_win_rate": rate,
        "training_rows": n,
    }


def fit(rows, names, ridge=BASELINE_RIDGE):
    """Preserve the incumbent fitter at its default; only allow bounded variants."""
    if type(ridge) not in (float, int) or ridge not in RIDGE_GRID:
        raise ValueError("unsupported ridge strength")
    return _ridge_fit(rows, names, ridge)


def probability_losses(model, rows):
    p = [predict_probability(model, r["features"]) for r in rows]
    y = [r["outcome"] for r in rows]
    return {
        "brier": math.fsum((a - b)**2 for a, b in zip(p, y)) / len(rows),
        "log_loss": -math.fsum(b * math.log(a) + (1-b) * math.log1p(-a)
                               for a, b in zip(p, y)) / len(rows),
    }


def choose_ridge(training, names):
    """Bounded, calendar-blocked forward tuning inside the training set only."""
    def game_day(row):
        return timestamp(row["start_utc"]).date()

    # The caller has already withheld the final holdout. Split by complete UTC
    # game dates so same-day results never straddle tuning partitions.
    days = sorted({game_day(row) for row in training})
    report = {"protocol": "nba_expanding_window_training_only_ridge_v1",
              "candidate_strengths": list(RIDGE_GRID), "baseline_strength": BASELINE_RIDGE,
              "selected_strength": BASELINE_RIDGE, "folds": [],
              "status": "kept_incumbent_insufficient_inner_evidence"}
    if len(days) < 6:
        return BASELINE_RIDGE, report
    breaks = [len(days)//2, 2*len(days)//3, 5*len(days)//6, len(days)]
    for lo, hi in zip(breaks, breaks[1:]):
        dates = set(days[lo:hi])
        validation = [r for r in training if game_day(r) in dates]
        if len(validation) < MIN_INNER_VALIDATION:
            continue
        cutoff = min(timestamp(r["snapshot_utc"]) for r in validation)
        past = [r for r in training if game_day(r) < days[lo]
                and timestamp(r["outcome_verified_at_utc"]) <= cutoff]
        if (len(past) < MIN_INNER_TRAIN or len({r["outcome"] for r in past}) != 2
                or len({r["outcome"] for r in validation}) != 2):
            continue
        metrics = {str(r): probability_losses(_ridge_fit(past, names, r), validation) for r in RIDGE_GRID}
        report["folds"].append({"training_games": len(past), "validation_games": len(validation),
                                "validation_start_day_utc": days[lo].isoformat(),
                                "validation_end_day_utc": days[hi-1].isoformat(),
                                "earliest_validation_snapshot_utc": iso(cutoff),
                                "last_training_outcome_observed_utc": iso(max(timestamp(r["outcome_verified_at_utc"]) for r in past)),
                                "metrics": metrics})
    if len(report["folds"]) != 3:
        return BASELINE_RIDGE, report
    report["status"] = "kept_incumbent_no_consistent_gain"
    eligible = []
    for r in RIDGE_GRID:
        if r == BASELINE_RIDGE:
            continue
        pairs = [(f["metrics"][str(r)], f["metrics"][str(BASELINE_RIDGE)]) for f in report["folds"]]
        log_gain = [base["log_loss"] - alt["log_loss"] for alt,base in pairs]
        brier_gain = [base["brier"] - alt["brier"] for alt,base in pairs]
        if sum(g > 0 for g in log_gain) == 3 and sum(g > 0 for g in brier_gain) >= 2 and (
                math.fsum(log_gain)/3 >= MIN_LOG_LOSS_GAIN and math.fsum(brier_gain) > 0):
            eligible.append((math.fsum(log_gain), r))
    if eligible:
        report["selected_strength"] = max(eligible)[1]
        report["status"] = "selected_consistent_training_only_gain"
    return report["selected_strength"], report


def predict_probability(model, features):
    if not isinstance(features, dict) or sorted(features) != model["features"]:
        raise ValueError("forecast feature schema must match training exactly")
    vector = []
    for name, mean, std in zip(
            model["features"], model["means"], model["standard_deviations"]):
        val = features[name]
        if (type(val) not in (int, float) or not math.isfinite(val)
                or abs(val) > 1e6):
            raise ValueError("invalid feature value")
        vector.append((val - mean) / std)
    score = model["coefficients"][0] + sum(
        a * b for a, b in zip(model["coefficients"][1:], vector))
    return max(1e-6, min(1 - 1e-6, sigmoid(score)))


def high_confidence_holdout(probs, labels):
    """Fixed, overlapping thresholds for the more likely side; reporting only."""
    out = []
    # No threshold is chosen from holdout results or used to promote a pick.
    for cutoff in (0.65, 0.70, 0.75, 0.80):
        chosen = [(max(p, 1 - p), (p >= 0.5) == bool(y))
                  for p, y in zip(probs, labels) if p >= cutoff or p <= 1 - cutoff + 1e-12]
        n = len(chosen)
        wins = sum(correct for _, correct in chosen)
        rate = wins / n if n else None
        mean = math.fsum(p for p, _ in chosen) / n if n else None
        out.append({
            "minimum_predicted_win_probability": cutoff,
            "games": n,
            "hits": wins,
            "holdout_coverage": round(n / len(labels), 6) if labels else None,
            "observed_hit_rate": round(rate, 6) if n else None,
            "mean_predicted": round(mean, 6) if n else None,
            "observed_minus_predicted": round(rate - mean, 6) if n else None,
            "evidence_status": "none" if not n else "small_sample" if n < 30 else "exploratory",
        })
    return out


def holdout_metrics(model, test):
    probs = [predict_probability(model, row["features"]) for row in test]
    labels = [row["outcome"] for row in test]
    prior = model["training_home_win_rate"]
    brier = sum((p - y) ** 2 for p, y in zip(probs, labels)) / len(test)
    base_brier = sum((prior - y) ** 2 for y in labels) / len(test)
    logloss = -sum(
        y * math.log(p) + (1 - y) * math.log(1 - p)
        for p, y in zip(probs, labels)) / len(test)
    base_logloss = -sum(
        y * math.log(prior) + (1 - y) * math.log(1 - prior)
        for y in labels) / len(test)
    # Grouped calibration has limited power on small holdouts.
    bins = []
    for low, high in ((0.0, 0.2), (0.2, 0.4), (0.4, 0.6),
                      (0.6, 0.8), (0.8, 1.000001)):
        indices = [i for i, p in enumerate(probs) if low <= p < high]
        if indices:
            bins.append({
                "range": [low, min(high, 1.0)], "count": len(indices),
                "mean_predicted": round(sum(probs[i] for i in indices) /
                                        len(indices), 6),
                "actual_rate": round(sum(labels[i] for i in indices) /
                                     len(indices), 6),
            })
    return {
        "holdout_games": len(test),
        "brier": round(brier, 6),
        "training_rate_baseline_brier": round(base_brier, 6),
        "log_loss": round(logloss, 6),
        "training_rate_baseline_log_loss": round(base_logloss, 6),
        "accuracy_at_0_5": round(sum((p >= 0.5) == bool(y)
                                   for p, y in zip(probs, labels)) /
                                   len(test), 6),
        "beats_prior_brier": brier < base_brier,
        "beats_prior_log_loss": logloss < base_logloss,
        "calibration_bins_exploratory": bins,
        "high_confidence_win_rates_exploratory": high_confidence_holdout(probs, labels),
    }


def moneyline_context_features(row):
    if row.get("context_version") == TRAVEL_VERSION:
        # Reuse v2 rest/defense validation without changing its existing contract.
        return dict(derive_matchup_features(dict(row, context_version=CONTEXT_VERSION),
                                           market="moneyline"),
                    **derive_travel_features(row))
    return derive_matchup_features(row, market="moneyline")


def train_engine(rows, as_of=None, min_train=MIN_TRAIN, min_test=MIN_TEST, *, probability_quality=False, context_version=None):
    """Train research model only on review-attested, point-in-time rows.

    The saved coefficients are fitted exclusively on chronologically earlier
    games. The untouched holdout is scored but NEVER refitted into this model.
    """
    if type(min_train) is not int or type(min_test) is not int or min_train < 2 or min_test < 2:
        raise ValueError("invalid sample thresholds")
    now = as_of or datetime.now(timezone.utc)
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("as_of must be a timezone-aware datetime")
    now = now.astimezone(timezone.utc)
    if context_version not in (None, CONTEXT_VERSION, TRAVEL_VERSION):
        raise ValueError("unsupported context version")
    accepted, withheld, not_qualified = [], 0, 0
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("historical row must be object")
        if row.get("context_version") != context_version:
            not_qualified += 1
            continue
        if row.get("qualified_for_challenger_backtest") is not True:
            not_qualified += 1
            continue
        qualified_history(row)
        key = row["event_id"]
        if key in seen:
            raise ValueError("duplicate NBA game in training evidence")
        seen.add(key)
        if (timestamp(row["start_utc"]) >= now or
                timestamp(row["snapshot_utc"]) > now or
                timestamp(row["outcome_verified_at_utc"]) > now):
            withheld += 1
            continue
        if context_version:
            try:
                features = dict(row["features"])
                if set(features) != {"pregame_away_prior_margin_avg", "pregame_away_prior_win_rate",
                                     "pregame_home_prior_margin_avg", "pregame_home_prior_win_rate"}:
                    raise ValueError("unexpected moneyline features")
                features.update(moneyline_context_features(row))
                row = dict(row, features=features)
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
                not_qualified += 1
                continue
        accepted.append(row)
    accepted.sort(key=lambda row: (timestamp(row["start_utc"]), row["event_id"]))
    report = {
        "stage": "challenger_001_nba_moneyline_probability_research",
        "as_of_utc": iso(now),
        "rows_received": len(rows),
        "rows_review_attested_and_settled": len(accepted),
        "unqualified_rows_excluded": not_qualified,
        "future_or_unsettled_rows_excluded": withheld,
        "minimum_training_games": min_train,
        "minimum_holdout_games": min_test,
        "result": BLOCKED,
        "source_review_flags_do_not_prove_independent_verification": True,
        "independently_certified_training_records": 0,
        "calibration_independently_certified": False,
        "certified_champion_001_predictions": 0,
        "certified_challenger_001_predictions": 0,
        "bet_ready_selections": 0,
        "automated_bets_placed": 0,
        "champion_001_modified": False,
    }
    if context_version == TRAVEL_VERSION:
        report["context_version"] = TRAVEL_VERSION
    if len(accepted) < min_train + min_test:
        report["blocker"] = "not_enough_point_in_time_review_attested_settled_nba_games"
        return report, None
    names = sorted(accepted[0]["features"])
    if any(sorted(row["features"]) != names for row in accepted):
        report["blocker"] = "inconsistent_feature_schema"
        return report, None
    split_index = int(len(accepted) * 0.8)
    split_day = timestamp(accepted[split_index]["start_utc"]).date()
    prior = [r for r in accepted if timestamp(r["start_utc"]).date() < split_day]
    test = [r for r in accepted if timestamp(r["start_utc"]).date() >= split_day]
    earliest_snapshot = min(timestamp(r["snapshot_utc"]) for r in test)
    eligible_train = [r for r in prior
                      if timestamp(r["outcome_verified_at_utc"]) <= earliest_snapshot]
    report["chronological_train_games"] = len(eligible_train)
    report["chronological_holdout_games"] = len(test)
    report["excluded_prior_unsettled_at_holdout_cutoff"] = len(prior)-len(eligible_train)
    report["holdout_first_snapshot_utc"] = iso(earliest_snapshot)
    if (len(eligible_train) < min_train or len(test) < min_test
            or len({r["outcome"] for r in eligible_train}) < 2
            or len({r["outcome"] for r in test}) < 2):
        report["blocker"] = "insufficient_disjoint_chronological_train_or_test_evidence"
        return report, None
    calibration = None
    if probability_quality:
        # Fixed incumbent fit in every OOF fold, avoiding tuning on OOF labels.
        report["probability_quality_version"] = QUALITY_VERSION
        report["walk_forward"], calibration = walk_forward(eligible_train, names, fit, predict_probability)
        if calibration is None:
            report["blocker"] = "insufficient_walk_forward_calibration_evidence"
            return report, None
        ridge, tuning = BASELINE_RIDGE, {"status":"fixed_incumbent_for_oof_calibration"}
    else:
        ridge, tuning = choose_ridge(eligible_train, names)
    held_model = fit(eligible_train, names, ridge=ridge)
    report["out_of_sample_exploratory_metrics"] = holdout_metrics(held_model, test)
    if probability_quality:
        report["untouched_holdout_calibration"] = holdout_calibration(held_model, test, calibration, predict_probability)
    report["training_only_model_selection"] = tuning
    old_fit = held_model if ridge == BASELINE_RIDGE else _ridge_fit(eligible_train, names, BASELINE_RIDGE)
    selected_loss, incumbent_loss = probability_losses(held_model, test), probability_losses(old_fit, test)
    report["same_holdout_incumbent_comparison"] = {
        "selected_ridge": ridge, "incumbent_ridge": BASELINE_RIDGE,
        "selected": selected_loss, "incumbent": incumbent_loss,
        "observed_gain_on_both_metrics": all(selected_loss[k] < incumbent_loss[k] for k in selected_loss),
        "holdout_used_to_choose_model": False, "real_world_improvement_established": False,
    }
    # Persist the exact training-only fit evaluated on the untouched holdout.
    # An all-games refit would contaminate this holdout and invalidate any
    # claim that the saved model's coefficients were tested out of sample.
    final = held_model
    model = {
        "version": VERSION,
        "lane": "Challenger-001",
        "market_type": "nba_home_moneyline",
        "status": "unverified_research_model_not_deployed",
        "trained_at_utc": iso(now),
        "historical_source_evidence_digest": digest(accepted),
        "fitted_training_evidence_digest": digest(eligible_train),
        "untouched_holdout_evidence_digest": digest(test),
        "last_training_event_start_utc": eligible_train[-1]["start_utc"],
        "holdout_start_utc": test[0]["start_utc"],
        "fit_partition": "chronological_training_only",
        "holdout_excluded_from_coefficients": True,
        "holdout_metrics_apply_to_saved_model": True,
        "holdout_metrics_apply_to_pre_refit_model_only": False,
        "fit": final,
        "ridge_strength": ridge,
        "training_only_model_selection_sha256": digest(tuning),
        "qualified_for_real_money_wagers": False,
        "champion_001_modified": False,
    }
    if probability_quality:
        model["probability_quality_version"] = QUALITY_VERSION
        model["calibration"] = calibration
    if context_version:
        model["context_version"] = context_version
        report["context_version"] = context_version
        base = [n for n in names if not n.startswith("ctx_")]
        restrict = lambda rows: [dict(r, features={n: r["features"][n] for n in base}) for r in rows]
        report["matched_holdout_without_context"] = holdout_metrics(fit(restrict(eligible_train), base), restrict(test))
    if context_version == TRAVEL_VERSION:
        # Measure only the extra venue/travel columns. Fixed identical ridge,
        # identical rows, and raw probabilities in both arms.
        without = [n for n in names if not n.startswith("ctx_travel_")]
        no_travel = lambda rows: [dict(r, features={n: r["features"][n] for n in without})
                                  for r in rows]
        report["matched_holdout_travel_ablation"] = {
            "games": len(test),
            "ridge": BASELINE_RIDGE,
            "with_travel": probability_losses(fit(eligible_train, names), test),
            "without_travel": probability_losses(fit(no_travel(eligible_train), without), no_travel(test)),
            "real_world_improvement_established": False,
        }
    model["artifact_sha256"] = digest(model)
    report["result"] = "fitted_unverified_research_model"
    report["fit_artifact_sha256"] = model["artifact_sha256"]
    report["saved_fit_did_not_include_holdout"] = True
    report["holdout_metrics_apply_to_saved_model"] = True
    report["retrained_artifact_has_independent_forward_performance"] = False
    report["warning"] = (
        "Dataset review flags and hashes alone do not validate real source "
        "history. Holdout results were measured on the same training-only "
        "coefficients saved in this artifact, but external source review "
        "and prospective calibration remain unverified. No independent "
        "certification, player prop probabilities or EV."
    )
    return report, model


def score_future_event(model, candidate, now=None):
    """Score only a genuinely future event with a reproducible research model."""
    observed = now or datetime.now(timezone.utc)
    if not isinstance(observed, datetime) or observed.tzinfo is None:
        raise ValueError("score time must be timezone-aware")
    observed = observed.astimezone(timezone.utc)
    if not isinstance(model, dict) or not isinstance(candidate, dict):
        raise ValueError("model and candidate must be objects")
    reject_untrusted_quantitative_evidence(candidate)
    check = dict(model)
    stored_digest = check.pop("artifact_sha256", None)
    if (not valid_digest(stored_digest) or digest(check) != stored_digest
            or model.get("version") != VERSION or model.get("lane") != "Challenger-001"
            or model.get("status") != "unverified_research_model_not_deployed"
            or model.get("fit_partition") != "chronological_training_only"
            or model.get("holdout_excluded_from_coefficients") is not True
            or model.get("holdout_metrics_apply_to_saved_model") is not True
            or model.get("champion_001_modified") is not False):
        raise ValueError("model artifact signature or safety metadata invalid")
    if (candidate.get("league") != "nba" or candidate.get("market_type") != "moneyline"
            or candidate.get("selection_type") != "home"
            or not isinstance(candidate.get("event_id"), str)
            or not candidate["event_id"].strip()):
        raise ValueError("future NBA home moneyline identity required")
    snapshot = timestamp(candidate.get("snapshot_utc"))
    start = timestamp(candidate.get("start_utc"))
    featured = timestamp(candidate.get("features_asof_utc"))
    status_time = timestamp(candidate.get("availability_checked_at_utc"))
    trained = timestamp(model["trained_at_utc"])
    if (not trained <= snapshot <= observed < start or featured > snapshot
            or not snapshot - timedelta(hours=2) <= status_time <= snapshot):
        raise ValueError("historical replay, unavailable status, or future-data leakage")
    if (candidate.get("availability_reviewed") is not True
            or any(not source_url(candidate.get(k)) for k in (
                "event_source_url", "feature_source_url", "availability_source_url"))):
        raise ValueError("source and injury/availability review attestations required")
    if candidate.get("context_version") != model.get("context_version"):
        raise ValueError("context schema mismatch")
    features = candidate.get("features")
    if model.get("context_version"):
        if not isinstance(features, dict) or set(features) != {"pregame_away_prior_margin_avg", "pregame_away_prior_win_rate",
                                     "pregame_home_prior_margin_avg", "pregame_home_prior_win_rate"}:
            raise ValueError("unexpected moneyline features")
        features = dict(features, **moneyline_context_features(candidate))
    raw = predict_probability(model["fit"], features)
    quality = {}
    p = raw
    if model.get("probability_quality_version"):
        if model["probability_quality_version"] != QUALITY_VERSION or not model.get("calibration"):
            raise ValueError("unknown or missing probability calibration")
        p = calibrate(raw, model["calibration"])
        quality = {"raw_research_probability_home_win": raw, "calibration": QUALITY_VERSION}
        if candidate.get("opposite_quote") is not None:
            from challenger_probability_quality import implied
            if (candidate.get("sportsbook") != "DraftKings" or candidate.get("market") != "moneyline"
                    or candidate.get("contract") != "full_game_moneyline" or candidate.get("line") is not None
                    or not observed-timedelta(minutes=15) <= timestamp(candidate["odds_snapshot_utc"]) <= snapshot
                    or not valid_digest(candidate.get("odds_snapshot_sha256"))):
                raise ValueError("invalid paired moneyline quote")
            quality.update(market_comparison(candidate, p))
            quality["break_even"] = implied(candidate["american_odds"])
            quality["research_ev"] = p/quality["break_even"]-1
    if model.get("context_version"):
        quality["context_version"] = model["context_version"]
    return {
        "stage": "challenger_001_prospective_research_only",
        "event_id": candidate["event_id"],
        "selection": "home",
        "market": "nba_moneyline",
        "model_version": VERSION,
        "model_sha256": stored_digest,
        "scored_at_utc": iso(observed),
        "snapshot_utc": iso(snapshot),
        "research_probability_home_win": round(p, 6),
        **quality,
        "market_implied_probability_used_as_model": False,
        "injury_review_attestation_is_not_independent_live_verification": True,
        "certified_prediction": False,
        "qualified_for_shadow_ledger": False,
        "bet_ready": False,
        "wager_stake": 0,
        "champion_001_modified": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", default="historical_results.jsonl")
    parser.add_argument("--output-dir", default="challenger_results/nba_probability")
    parser.add_argument("--candidate", help="single future NBA event JSON; research only")
    parser.add_argument("--probability-quality", action="store_true", help="Walk-forward calibrated research fit")
    context = parser.add_mutually_exclusive_group()
    context.add_argument("--matchup-context", action="store_true", help="Train contextual research cohort only")
    context.add_argument("--travel-context", action="store_true", help="Train reviewed venue/travel research cohort only")
    args = parser.parse_args(argv)
    dest = Path(args.output_dir)
    dest.mkdir(parents=True, exist_ok=True)
    history_path = Path(args.history)
    # This directory represents the current attempt, never a registry of prior fits.
    # Do not let a previous successful fit survive a blocked or failed run.
    outputs = [dest / name for name in ("research_model.json", "research_forecast.json", "report.json")]
    inputs = [history_path] + ([Path(args.candidate)] if args.candidate else [])
    if any(source.resolve() == target.resolve() for source in inputs for target in outputs):
        raise ValueError("training input must not overlap run output")
    for target in outputs:
        target.unlink(missing_ok=True)
    rows = ([json.loads(line) for line in history_path.read_text(encoding="utf-8").splitlines()
             if line.strip()] if history_path.is_file() else [])
    version = TRAVEL_VERSION if args.travel_context else CONTEXT_VERSION if args.matchup_context else None
    report, model = train_engine(rows, probability_quality=args.probability_quality, context_version=version)
    if model is not None:
        (dest / "research_model.json").write_text(
            json.dumps(model, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    if args.candidate:
        if model is None:
            report["forecast_status"] = "blocked_no_qualified_model"
        else:
            candidate = json.loads(Path(args.candidate).read_text(encoding="utf-8"))
            projection = score_future_event(model, candidate)
            (dest / "research_forecast.json").write_text(
                json.dumps(projection, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            report["forecast_status"] = "uncertified_research_projection_only"
    (dest / "report.json").write_text(
        json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
