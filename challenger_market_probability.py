"""Challenger market research fitting; no certification or deployment."""
from datetime import datetime, timezone
import math
from challenger_nba_probability import fit, holdout_metrics, valid_digest
from challenger_prospective_outcome_validation import instant
from v8_nba_training_intake import market_feature_review

def train_market(rows, market, contract, now=None):
    """Fit one fixed market contract (statistic, side, settlement convention).
    Half-point lines only; review attestations are not independent proof.
    """
    now = now or datetime.now(timezone.utc)
    report = dict(status="HOLD", market=market, contract=contract,
                  certified_predictions=0, champion_001_modified=False)
    if market not in ("spread", "total", "player_prop", "player_combo") or not contract:
        raise ValueError("invalid market contract")
    accepted = []
    seen = set()
    for row in rows:
        if row.get("market") != market or row.get("contract") != contract:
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
    return report, dict(market=market, contract=contract, fit=model,
                        qualified_for_real_money_wagers=False,
                        champion_001_modified=False)
