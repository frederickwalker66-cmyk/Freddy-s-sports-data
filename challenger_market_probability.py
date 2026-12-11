"""Challenger market research fitting; no certification or deployment."""
from datetime import datetime, timezone, timedelta
import math
import json
from pathlib import Path
from challenger_nba_matchup_context import VERSION as CONTEXT_VERSION, derive_matchup_features
from challenger_nba_probability import fit, holdout_metrics, valid_digest, digest, predict_probability
from challenger_prospective_outcome_validation import instant
from v8_nba_training_intake import market_feature_review

def checked_context(row, market):
    policy = json.loads(Path(__file__).with_name(
        "challenger_market_learning_policy.json").read_text(encoding="utf-8"))
    if set(row["features"]) != set(policy["markets"][market]):
        raise ValueError("unexpected base market features")
    return derive_matchup_features(row, market=market)


def train_market(rows, market, contract, now=None, *, context_version=None):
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
        features = dict(row["features"])
        if context_version:
            try:
                features.update(checked_context(row, market))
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
    report["status"] = "FITTED_UNVERIFIED_RESEARCH_ONLY"
    artifact = dict(market=market, contract=contract, fit=model,
                    trained_at_utc=now.isoformat(), lane="Challenger-001",
                    training_digest=digest(train), holdout_digest=digest(test),
                    qualified_for_real_money_wagers=False,
                    champion_001_modified=False)
    if context_version:
        artifact["context_version"] = context_version
        baseline_names = [n for n in names if not n.startswith("ctx_")]
        baseline = lambda rows: [dict(r, features={n: r["features"][n] for n in baseline_names}) for r in rows]
        report["matched_holdout_without_context"] = holdout_metrics(fit(baseline(train), baseline_names), baseline(test))
    artifact["artifact_sha256"] = digest(artifact)
    return report, artifact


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
    if candidate.get("context_version") != model.get("context_version"):
        raise ValueError("context schema mismatch")
    features = dict(candidate["features"])
    if model.get("context_version"):
        features.update(checked_context(candidate, model["market"]))
    if model["market"] == "player_combo":
        features["combo_mean"] = sum(features.pop("component_distributions"))
        features["combo_variance"] = sum(map(sum,features.pop("covariance")))
    features["line"] = line
    p = predict_probability(model["fit"],features)
    decimal = 1 + (odds/100 if odds>0 else 100/abs(odds))
    return dict(status="HOLD", research_probability=p, break_even=1/decimal,
                research_ev=p*decimal-1, positive_research_ev=(p*decimal-1)>0,
                selection_id=candidate.get("selection_id"), event_id=candidate["event_id"],
                market=model["market"], contract=model["contract"], line=line,
                american_odds=odds, model_sha256=sha, scored_at_utc=now.isoformat(),
                certified_prediction=False, bet_ready=False, wager_stake=0,
                champion_001_modified=False)
