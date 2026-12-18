"""Challenger market research fitting; no certification or deployment."""
from datetime import datetime, timezone, timedelta
import math
import json
from pathlib import Path
from challenger_nba_matchup_context import VERSION as CONTEXT_VERSION, derive_matchup_features, pace_possession_review
from challenger_probability_quality import (VERSION as QUALITY_VERSION, walk_forward,
    holdout_calibration, calibrate, market_comparison, count_bank, count_distribution, count_holdout_diagnostics)
from challenger_nba_probability import fit, holdout_metrics, valid_digest, digest, predict_probability
from challenger_prospective_outcome_validation import instant
from v8_nba_training_intake import market_feature_review

def train_market(rows, market, contract, now=None, *, probability_quality=False, context_version=None):
    """Fit one fixed market contract (statistic, side, settlement convention).
    Half-point lines only; review attestations are not independent proof.
    """
    now = now or datetime.now(timezone.utc)
    report = dict(status="HOLD", market=market, contract=contract,
                  certified_predictions=0, champion_001_modified=False)
    if market not in ("spread", "total", "player_prop", "player_combo") or not contract:
        raise ValueError("invalid market contract")
    if context_version not in (None, CONTEXT_VERSION):
        raise ValueError("unsupported context version")
    if context_version:
        report["context_version"] = context_version
    if probability_quality:
        report["probability_quality_version"] = QUALITY_VERSION
        required = set(json.loads(Path(__file__).with_name(
            "challenger_market_learning_policy.json").read_text(encoding="utf-8"))["markets"][market])
    accepted = []
    seen = set()
    for row in rows:
        if (row.get("market") != market or row.get("contract") != contract
                or row.get("context_version") != context_version):
            continue
        if not all(row.get(k) is True for k in
                   ("independent_asof_review", "independent_outcome_review")):
            continue
        if not all(valid_digest(row.get(k)) for k in
                   ("feature_snapshot_sha256", "outcome_snapshot_sha256")):
            continue
        if market_feature_review([row], now)["counts"].get(market+"_schema_screened") != 1:
            continue
        line = row.get("line")
        if type(line) not in (int, float) or not math.isfinite(line) or abs(line)>10000 or line % 1 != .5:
            continue
        if type(row.get("outcome")) is not int or row["outcome"] not in (0, 1):
            continue
        start = instant(row["start_utc"])
        settled = instant(row["outcome_verified_at_utc"])
        if not start < settled <= now:
            continue
        event = row.get("event_id")
        if not isinstance(event, str) or not event or event in seen:
            raise ValueError("missing or duplicate event; one row per event per contract")
        seen.add(event)
        if probability_quality and set(row["features"]) != required:
            continue
        features = dict(row["features"])
        if context_version:
            try:
                features.update(derive_matchup_features(row, market=market))
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                continue
        if market == "player_combo":
            means = features.pop("component_distributions")
            covariance = features.pop("covariance")
            features["combo_mean"] = sum(means)
            features["combo_variance"] = sum(map(sum, covariance))
        features["line"] = line
        if any(type(x) not in (int,float) or not math.isfinite(x) or abs(x)>1e6 for x in features.values()):
            continue
        accepted.append(dict(row, features=features))
    accepted.sort(key=lambda r: instant(r["start_utc"]))
    report["review_attested_rows"] = len(accepted)
    if len(accepted)<250:
        return report, None
    day = instant(accepted[int(len(accepted)*.8)]["start_utc"]).date()
    test = [r for r in accepted if instant(r["start_utc"]).date() >= day]
    cutoff = min(instant(r["snapshot_utc"]) for r in test)
    train = [r for r in accepted if instant(r["start_utc"]).date()<day
             and instant(r["outcome_verified_at_utc"]) <= cutoff]
    report.update(train_rows=len(train), holdout_rows=len(test))
    if len(train)<200 or len(test)<50 or any(len({r["outcome"] for r in part})<2 for part in (train,test)):
        return report, None
    names = sorted(train[0]["features"])
    if any(sorted(r["features"]) != names for r in train+test):
        return report, None
    model = fit(train,names)
    report["metrics"] = holdout_metrics(model,test)
    calibration = None
    if probability_quality:
        report["walk_forward"], calibration = walk_forward(train, names, fit, predict_probability)
        if calibration is None:
            report["blocker"] = "insufficient_walk_forward_calibration_evidence"
            return report, None
        report["untouched_holdout_calibration"] = holdout_calibration(model, test, calibration, predict_probability)
    report["status"] = "FITTED_UNVERIFIED_RESEARCH_ONLY"
    artifact = dict(market=market, contract=contract, fit=model,
                    trained_at_utc=now.isoformat(), lane="Challenger-001",
                    training_digest=digest(train), holdout_digest=digest(test),
                    qualified_for_real_money_wagers=False,
                    champion_001_modified=False)
    if probability_quality:
        artifact["probability_quality_version"] = QUALITY_VERSION
        artifact["calibration"] = calibration
        if market in ("player_prop", "player_combo"):
            artifact["count_bank"] = count_bank(train, names)
            report["review_attested_count_bank_rows"] = len(artifact["count_bank"]["rows"])
            report["untouched_holdout_count_distribution"] = count_holdout_diagnostics(artifact["count_bank"], model, test)
    if context_version:
        artifact["context_version"] = context_version
        baseline_names = [n for n in names if not n.startswith("ctx_")]
        baseline = lambda rows: [dict(r, features={n: r["features"][n] for n in baseline_names}) for r in rows]
        report["matched_holdout_without_context"] = holdout_metrics(fit(baseline(train), baseline_names), baseline(test))
    if market in ("player_prop", "player_combo"):
        report["minutes_mixture_comparison"] = compare_minutes_mixture(train, test)
    artifact["artifact_sha256"] = digest(artifact)
    return report, artifact


def player_readiness_review(candidate, *, now):
    """Fail-closed shortlist readiness diagnostics, not a probability model.
    
    Evidence fields are review attestations only. This does not authenticate
    the provider, certify odds, or authorize a wager.
    """
    if candidate.get("market") not in ("player_prop", "player_combo"):
        return {"status": "NOT_APPLICABLE", "shortlist_eligible": None,
                "blockers": []}
    blockers = []
    evidence = candidate.get("player_readiness_evidence")
    if not isinstance(evidence, dict):
        return {"status": "HOLD", "shortlist_eligible": False,
                "blockers": ["missing_player_readiness_evidence"]}
    for key in ("event_id", "person_id"):
        if not isinstance(candidate.get(key), str) or not candidate[key] or evidence.get(key) != candidate[key]:
            blockers.append("player_readiness_identity_mismatch_" + key)
    if not valid_digest(evidence.get("source_sha256")):
        blockers.append("missing_player_readiness_source_digest")
    try:
        snap = instant(candidate["snapshot_utc"])
        start = instant(candidate["start_utc"])
        checked = instant(evidence["availability_checked_at_utc"])
        projected = instant(evidence["minutes_projected_at_utc"])
        if not snap <= now < start or not now-timedelta(minutes=30) <= checked <= snap:
            blockers.append("stale_or_invalid_player_availability")
        if not now-timedelta(minutes=30) <= projected <= snap:
            blockers.append("stale_or_invalid_minutes_projection")
    except (KeyError, ValueError, TypeError, OverflowError):
        blockers.append("missing_or_invalid_player_readiness_timestamps")
    if evidence.get("availability") != "confirmed_active":
        blockers.append("player_not_confirmed_active")
    if evidence.get("minutes_restriction") != "none_confirmed":
        blockers.append("minutes_restriction_or_uncertainty")
    if evidence.get("rotation_reviewed") is not True:
        blockers.append("rotation_not_reviewed")
    minutes = (evidence.get("minutes_low"), evidence.get("minutes_mean"),
               evidence.get("minutes_high"))
    if (not all(type(v) in (int, float) and math.isfinite(v) and 0 < v <= 73
                for v in minutes) or not minutes[0] <= minutes[1] <= minutes[2]):
        blockers.append("invalid_minutes_projection_interval")
    else:
        feature_minutes = candidate.get("features", {}).get("minutes")
        if (type(feature_minutes) not in (int, float) or not math.isfinite(feature_minutes)
                or not math.isclose(feature_minutes, minutes[1], abs_tol=0.01, rel_tol=0)):
            blockers.append("minutes_feature_projection_mismatch")
    return {"status": "HOLD" if blockers else "REVIEW_ATTESTED_ONLY",
            "shortlist_eligible": False if blockers else None,
            "blockers": blockers,
            "independent_authentication": False}


def player_scenario_sensitivity(model, candidate, features, readiness, *, now):
    """Stress test the incumbent fit with reviewed minutes/usage scenarios.
    
    No invented scenario weights, no new engine, no probability substitution.
    Combo scenarios require explicit component means and covariance, not
    proportional scaling of a stat line. Not a calibrated predictive interval.
    """
    def hold(reason):
        return {"status": "HOLD", "blocker": reason, "calibrated_interval": False}
    market = candidate.get("market")
    if market not in ("player_prop", "player_combo"):
        return {"status": "NOT_APPLICABLE"}
    if readiness.get("status") != "REVIEW_ATTESTED_ONLY":
        return hold("player_readiness_not_reviewed")
    block = candidate.get("player_scenario_evidence")
    if not isinstance(block, dict):
        return hold("missing_reviewed_scenario_evidence")
    if any(block.get(k) != candidate.get(k) for k in ("event_id", "person_id", "contract")):
        return hold("scenario_identity_mismatch")
    if not valid_digest(block.get("source_sha256")) or block.get("teammate_usage_reviewed") is not True:
        return hold("missing_scenario_or_teammate_usage_review")
    try:
        observed = instant(block["as_of_utc"])
        if not now-timedelta(minutes=30) <= observed <= instant(candidate["snapshot_utc"]):
            return hold("stale_or_future_scenario_evidence")
        scenarios = block["scenarios"]
        if not isinstance(scenarios, dict) or set(scenarios) != {"low", "base", "high"}:
            return hold("three_exact_scenarios_required")
        keys = {"minutes", "usage"}
        if market == "player_combo":
            keys |= {"component_distributions", "covariance"}
        original = candidate["features"]
        if scenarios["base"] != {k: original[k] for k in keys}:
            return hold("base_scenario_mismatch")
        probabilities = {}
        for label in ("low", "base", "high"):
            scenario = scenarios[label]
            if not isinstance(scenario, dict) or set(scenario) != keys:
                return hold("invalid_scenario_feature_allowlist")
            expected = candidate["player_readiness_evidence"]["minutes_" + ("mean" if label == "base" else label)]
            minutes = scenario["minutes"]
            if type(minutes) not in (float, int) or not math.isclose(minutes, expected, rel_tol=0, abs_tol=.01):
                return hold("scenario_minutes_mismatch")
            revised = dict(original, **scenario)
            if market_feature_review([dict(candidate, features=revised)], now, prospective=True)["counts"].get(market+"_schema_screened") != 1:
                return hold("scenario_schema_rejected")
            if market == "player_combo" and len(revised["component_distributions"]) != len(original["component_distributions"]):
                return hold("scenario_component_count_mismatch")
            x = dict(features, minutes=minutes, usage=scenario["usage"])
            if market == "player_combo":
                x["combo_mean"] = sum(scenario["component_distributions"])
                x["combo_variance"] = sum(map(sum, scenario["covariance"]))
            raw = predict_probability(model["fit"], x)
            p = calibrate(raw, model.get("calibration")) if model.get("probability_quality_version") else raw
            if not math.isfinite(p) or not 0 <= p <= 1:
                return hold("invalid_scenario_score")
            probabilities[label] = p
        return {"status": "REVIEW_ATTESTED_SENSITIVITY_ONLY",
                "scenario_research_scores": probabilities,
                "min_score": min(probabilities.values()), "max_score": max(probabilities.values()),
                "score_range": max(probabilities.values())-min(probabilities.values()),
                "scenario_weights": None, "mixture_probability": None,
                "calibrated_interval": False, "independent_authentication": False,
                "baseline_probability_replaced": False}
    except (KeyError, ValueError, TypeError, OverflowError, AttributeError):
        return hold("invalid_scenario_evidence")


def score_future_market(model, candidate, now=None):
    """Prospective research only; no release or wagering authorization."""
    now = now or datetime.now(timezone.utc)
    check = dict(model)
    sha = check.pop("artifact_sha256", None)
    if not valid_digest(sha) or digest(check) != sha or model.get("lane") != "Challenger-001" or model.get("champion_001_modified") is not False:
        raise ValueError("invalid model artifact")
    if any(candidate.get(k) != model.get(k) for k in ("market", "contract")):
        raise ValueError("contract mismatch")
    if candidate.get("league") != "nba" or not candidate.get("event_id"):
        raise ValueError("missing NBA event identity")
    snap, start = instant(candidate["snapshot_utc"]), instant(candidate["start_utc"])
    if not instant(model["trained_at_utc"]) <= snap <= now < start:
        raise ValueError("not prospective")
    if not now-timedelta(minutes=15) <= instant(candidate["odds_snapshot_utc"]) <= snap or now-snap > timedelta(minutes=15):
        raise ValueError("stale quote")
    if not instant(candidate["features_asof_utc"]) <= snap or not snap-timedelta(hours=2) <= instant(candidate["availability_checked_at_utc"]) <= snap:
        raise ValueError("invalid feature or availability timestamp")
    if candidate.get("availability_reviewed") is not True or candidate.get("sportsbook") != "DraftKings":
        raise ValueError("availability or sportsbook missing")
    if not valid_digest(candidate.get("feature_snapshot_sha256")) or not valid_digest(candidate.get("odds_snapshot_sha256")):
        raise ValueError("evidence digest missing")
    if market_feature_review([candidate], now, prospective=True)["counts"].get(model["market"]+"_schema_screened") != 1:
        raise ValueError("feature review failed")
    line = candidate["line"]
    odds = candidate["american_odds"]
    if type(line) not in (int,float) or not math.isfinite(line) or abs(line)>10000 or line%1 != .5:
        raise ValueError("half-point line required")
    if type(odds) is not int or not 100 <= abs(odds) <= 100000:
        raise ValueError("invalid American odds")
    if model.get("probability_quality_version"):
        if model["probability_quality_version"] != QUALITY_VERSION or not model.get("calibration"):
            raise ValueError("unknown or missing probability calibration")
        required = set(json.loads(Path(__file__).with_name(
            "challenger_market_learning_policy.json").read_text(encoding="utf-8"))["markets"][model["market"]])
        if set(candidate["features"]) != required:
            raise ValueError("unexpected market features")
    if candidate.get("context_version") != model.get("context_version"):
        raise ValueError("context schema mismatch")
    features = dict(candidate["features"])
    if model.get("context_version"):
        features.update(derive_matchup_features(candidate, market=model["market"]))
    if model["market"] == "player_combo":
        features["combo_mean"] = sum(features.pop("component_distributions"))
        features["combo_variance"] = sum(map(sum,features.pop("covariance")))
    features["line"] = line
    raw = predict_probability(model["fit"],features)
    p = calibrate(raw, model.get("calibration")) if model.get("probability_quality_version") else raw
    quality = {}
    if model.get("probability_quality_version"):
        quality = dict(raw_research_probability=raw, calibration=QUALITY_VERSION,
                       **market_comparison(candidate, p))
        quality["count_distribution_research_only"] = count_distribution(
            model.get("count_bank"), model["fit"], candidate, features)
    if model.get("context_version"):
        quality["context_version"] = model["context_version"]
    readiness = player_readiness_review(candidate, now=now)
    sensitivity = player_scenario_sensitivity(model, candidate, features, readiness, now=now)
    if model["market"] in ("player_prop", "player_combo"):
        mixture = {"status": "HOLD", "reason": "missing_minutes_mixture",
                   "baseline_probability_replaced": False}
        if "minutes_mixture" in candidate:
            from challenger_nba_minutes_mixture import minutes_moments
            mean, variance = minutes_moments(candidate["minutes_mixture"])
            mixture = {"status": "UNVERIFIED_RESEARCH_DIAGNOSTIC",
                       "expected_regulation_minutes": mean,
                       "regulation_minutes_variance": variance,
                       "baseline_probability_replaced": False,
                       "independently_authenticated": False}
        quality["minutes_mixture_review"] = mixture

    from v8_nba_player_recent_form import matchup_form_review
    form_matchup = matchup_form_review(candidate, {k:v for k,v in features.items() if k.startswith("ctx_")}, readiness)
    pace_review = pace_possession_review(candidate, market=model["market"], context_features={k:v for k,v in features.items() if k.startswith("ctx_")})
    decimal = 1 + (odds/100 if odds>0 else 100/abs(odds))
    return dict(status="HOLD", research_probability=p, break_even=1/decimal,
                research_ev=p*decimal-1, positive_research_ev=(p*decimal-1)>0,
                selection_id=candidate.get("selection_id"), event_id=candidate["event_id"],
                market=model["market"], contract=model["contract"], line=line,
                american_odds=odds, model_sha256=sha, scored_at_utc=now.isoformat(),
                certified_prediction=False, bet_ready=False, wager_stake=0,
                shortlist_eligible=False, probability_use="research_only",
                champion_001_modified=False, player_readiness=readiness,
                player_scenario_sensitivity=sensitivity, player_form_matchup_review=form_matchup, pace_possession_review=pace_review, **quality)

def compare_minutes_mixture(train, test):
    """Matched research comparison, never promotes or replaces incumbent.
    Review attestations are not independent source authentication.
    """
    from challenger_nba_minutes_mixture import minutes_moments
    def eligible(row):
        try:
            block = row["minutes_mixture_evidence"]
            if not isinstance(row.get("person_id"), str) or not row["person_id"]:
                return False
            if any(block.get(k) != row.get(k) for k in ("event_id","person_id","contract")):
                return False
            if block.get("independent_review") is not True or not valid_digest(block.get("source_sha256")):
                return False
            if not instant(block["as_of_utc"]) <= instant(row["snapshot_utc"]) < instant(row["start_utc"]):
                return False
            minutes_moments(row["minutes_mixture"])
            return math.isclose(row["minutes_mixture"]["competitive_minutes"],
                                row["features"]["minutes"], abs_tol=1e-6, rel_tol=0)
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            return False
    a, b = [r for r in train if eligible(r)], [r for r in test if eligible(r)]
    result = dict(status="HOLD", train_rows=len(a), holdout_rows=len(b),
                  independently_authenticated=False, baseline_probability_replaced=False)
    if len(a)<200 or len(b)<50 or any(len({r["outcome"] for r in part})<2 for part in (a,b)):
        return result
    def extended(rows):
        out = []
        for r in rows:
            m,v = minutes_moments(r["minutes_mixture"])
            out.append(dict(r, features=dict(r["features"], mixture_mean=m, mixture_variance=v)))
        return out
    # Fail closed if the matched cohort has inconsistent feature schemas.
    names = set(a[0]["features"])
    if any(set(r["features"]) != names for r in a+b):
        result["blocker"] = "inconsistent_matched_feature_schema"
        return result
    if {"mixture_mean", "mixture_variance"} & names:
        result["blocker"] = "reserved_mixture_feature_collision"
        return result
    aa,bb = extended(a),extended(b)
    for label, x,y in (("baseline",a,b),("extended",aa,bb)):
        names = sorted(x[0]["features"])
        fitted = fit(x,names)
        folds, calibration = walk_forward(x,names,fit,predict_probability)
        if calibration is None:
            result["blocker"] = "insufficient_matched_calibration"
            return result
        result[label] = holdout_calibration(fitted,y,calibration,predict_probability)
    result["status"] = "MATCHED_RESEARCH_COMPARISON_ONLY"
    return result
