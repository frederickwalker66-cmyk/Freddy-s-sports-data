"""Probability-quality utilities for existing Challenger-001 fits; research only."""
from collections import Counter
from datetime import timedelta
import math
import random

from challenger_prospective_outcome_validation import instant

VERSION = "challenger_probability_quality_v1"


def implied(odds):
    if type(odds) is not int or not 100 <= abs(odds) <= 100000:
        raise ValueError("invalid American odds")
    return abs(odds)/(abs(odds)+100) if odds < 0 else 100/(odds+100)


def market_comparison(candidate, probability):
    """No-vig normalization of an explicitly paired, contemporaneous binary quote.
    Never use this market benchmark as a model feature or predicted probability.
    """
    pair = candidate.get("opposite_quote")
    if pair is None:
        return {"fair_market_probability": None, "model_minus_fair_market": None}
    fields = ("event_id", "market", "contract", "line", "sportsbook", "odds_snapshot_utc")
    if not isinstance(pair, dict) or any(k not in pair or pair[k] != candidate.get(k) for k in fields):
        raise ValueError("opposite quote contract or time mismatch")
    if (not candidate.get("selection_id") or not pair.get("selection_id")
            or pair["selection_id"] == candidate["selection_id"]
            or pair.get("complement_of") != candidate["selection_id"]
            or pair.get("same_binary_settlement_reviewed") is not True):
        raise ValueError("unreviewed binary complement")
    from re import fullmatch
    if not isinstance(pair.get("odds_snapshot_sha256"), str) or not fullmatch(r"[0-9a-f]{64}", pair["odds_snapshot_sha256"]):
        raise ValueError("missing opposing price evidence")
    a, b = implied(candidate["american_odds"]), implied(pair["american_odds"])
    fair = a/(a+b)
    return {"fair_market_probability": fair, "market_overround": a+b-1,
            "model_minus_fair_market": probability-fair,
            "devig_method": "proportional_two_way", "paired_quote_review_attested": True}


def sigmoid(x):
    return 1/(1+math.exp(-max(-35, min(35, x))))


def logit(p):
    p = min(1-1e-6, max(1e-6, p))
    return math.log(p/(1-p))


def calibrate(p, calibration):
    if not calibration:
        return p
    return sigmoid(calibration["intercept"]+calibration["slope"]*logit(p))


def diagnostics(predictions):
    if not predictions:
        return None
    n = len(predictions)
    bins = []
    for i in range(5):
        group = [(p,y) for p,y in predictions if min(4,int(p*5)) == i]
        if group:
            bins.append({"lower": i/5, "upper": (i+1)/5, "n": len(group),
                         "mean_prediction": sum(p for p,_ in group)/len(group),
                         "observed": sum(y for _,y in group)/len(group)})
    return {"n": n, "brier": sum((p-y)**2 for p,y in predictions)/n,
            "log_loss": -sum(y*math.log(max(p,1e-12))+(1-y)*math.log(max(1-p,1e-12))
                             for p,y in predictions)/n,
            "reliability_bins": bins}


def walk_forward(rows, names, fit, predict, *, min_train=60, min_validation=20):
    """Expanding chronological validation blocks; no outcomes unavailable at cutoff.
    The caller must pass only the outer training partition, never its holdout.
    """
    days = sorted({instant(r["start_utc"]).date() for r in rows})
    folds, pairs = [], []
    cuts = [len(days)//2, 2*len(days)//3, 5*len(days)//6, len(days)]
    for lo, hi in zip(cuts,cuts[1:]):
        if lo >= hi:
            continue
        validation = [r for r in rows if days[lo] <= instant(r["start_utc"]).date() <= days[hi-1]]
        if len(validation) < min_validation:
            continue
        cutoff = min(instant(r["snapshot_utc"]) for r in validation)
        past = [r for r in rows if instant(r["start_utc"]).date() < days[lo]
                and instant(r["outcome_verified_at_utc"]) <= cutoff]
        if len(past)<min_train or len({r["outcome"] for r in past}) != 2:
            continue
        model = fit(past,names)
        predictions = [(predict(model,r["features"]), r["outcome"]) for r in validation]
        pairs.extend(predictions)
        folds.append({"train":len(past),"validation":len(validation),
                      "validation_first_day":str(days[lo]),"validation_last_day":str(days[hi-1]),
                      "earliest_snapshot":cutoff.isoformat(),
                      "latest_training_outcome":max(instant(r["outcome_verified_at_utc"]) for r in past).isoformat(),
                      "raw_metrics":diagnostics(predictions)})
    report = {"protocol":VERSION,"folds":folds,"oof_raw":diagnostics(pairs),
              "calibrator_fit_on_outer_holdout":False,"status":"HOLD_INSUFFICIENT_OOF"}
    if len(folds)!=3 or len(pairs)<60 or min(sum(y for _,y in pairs),sum(1-y for _,y in pairs))<10:
        return report,None
    # Monotone, regularized Platt scaling fitted to earlier out-of-fold scores.
    slope, intercept = 1., 0.
    for _ in range(600):
        errors = [(sigmoid(intercept+slope*logit(p))-y,logit(p)) for p,y in pairs]
        intercept -= .03*sum(e for e,_ in errors)/len(errors)
        slope = min(5.,max(0.,slope-.03*(sum(e*x for e,x in errors)/len(errors)+.05*(slope-1))))
    calibration = {"method":"monotone_regularized_platt","slope":slope,"intercept":intercept,
                   "oof_samples":len(pairs)}
    report["status"]="OOF_CALIBRATOR_FITTED_RESEARCH_ONLY"
    # In-sample calibration-fit diagnostics are explicitly not unbiased validation.
    report["oof_calibrator_fit_only"]=diagnostics([(calibrate(p,calibration),y) for p,y in pairs])
    return report,calibration


def holdout_calibration(model, rows, calibration, predict):
    raw=[(predict(model,r["features"]),r["outcome"]) for r in rows]
    return {"raw":diagnostics(raw),
            "calibrated":diagnostics([(calibrate(p,calibration),y) for p,y in raw]) if calibration else None,
            "holdout_used_to_fit_calibrator":False}


def count_bank(rows, names):
    """Retain independently review-attested discrete outcome observations in training only.
    Bank is exact person/contract cohort; does not substitute the incumbent probability.
    """
    keys=[n for n in names if n!="line"]
    bank=[]
    for row in rows:
        count, person = row.get("observed_count"), row.get("person_id")
        side = row.get("count_side")
        if (row.get("count_outcome_reviewed") is not True or type(count) is not int
                or not 0<=count<=300 or not isinstance(person,str) or not person
                or side not in ("over","under") or row["line"] < 0):
            continue
        label=int(count>row["line"]) if side=="over" else int(count<row["line"])
        if label != row["outcome"]:
            continue
        bank.append({"person_id":person,"side":side,"count":count,
                     "x":[row["features"][n] for n in keys]})
    return {"features":keys,"rows":bank[-20000:]}


def count_distribution(bank, fit_model, candidate, features, *, draws=20000):
    """Conditional empirical resampling of actual integer outcomes.
    Uses nearest standardized pregame contexts, excludes betting line from distance.
    This is a diagnostic distribution, not calibrated probability or joint SGP simulation.
    """
    if not bank or candidate.get("count_side") not in ("over","under"):
        return None
    keys=bank["features"]
    scales=dict(zip(fit_model["features"],fit_model["standard_deviations"]))
    same=[r for r in bank["rows"] if r["person_id"]==candidate.get("person_id")
          and r["side"]==candidate["count_side"]]
    if len(same)<30:
        return None
    nearest=sorted(same,key=lambda r:sum(((v-features[k])/max(scales[k],1e-9))**2
                                         for k,v in zip(keys,r["x"])))[:80]
    values=[r["count"] for r in nearest]
    rng=random.Random(731001)
    counts=Counter(rng.choices(values,k=draws))
    over=sum(n for k,n in counts.items() if k>candidate["line"])/draws
    under=sum(n for k,n in counts.items() if k<candidate["line"])/draws
    return {"method":"context_neighbor_empirical_resampling","neighbors":len(values),
            "draws":draws,"seed":731001,"mass":{str(k):n/draws for k,n in sorted(counts.items())},
            "over_probability_research":over,"under_probability_research":under,
            "mean":sum(k*n for k,n in counts.items())/draws,
            "calibrated":False,"joint_parlay_probability":None}


def count_holdout_diagnostics(bank, fit_model, holdout):
    """Untouched holdout evaluation of the discrete diagnostic, never a release gate."""
    pairs=[]
    abs_errors=[]
    for row in holdout:
        count=row.get("observed_count")
        if row.get("count_outcome_reviewed") is not True or type(count) is not int or not 0<=count<=300:
            continue
        if row.get("count_side") not in ("over","under"):
            continue
        label=int(count>row["line"]) if row["count_side"]=="over" else int(count<row["line"])
        if label!=row["outcome"]:
            continue
        dist=count_distribution(bank,fit_model,row,row["features"],draws=2000)
        if dist is None:
            continue
        pairs.append((dist[row["count_side"]+"_probability_research"],label))
        abs_errors.append(abs(dist["mean"]-count))
    return {"eligible_holdout_rows":len(pairs),"total_holdout_rows":len(holdout),
            "probability_diagnostics":diagnostics(pairs),
            "count_mean_absolute_error":sum(abs_errors)/len(abs_errors) if abs_errors else None,
            "calibrated":False,"holdout_used_for_fit":False}
