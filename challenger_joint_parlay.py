"""Dependence-agnostic bounds; never substitutes for a fitted joint model."""
import math

def parlay_bounds(legs, american_odds):
    if not 2<=len(legs)<=8 or type(american_odds) is not int or abs(american_odds)<100:
        raise ValueError("invalid ticket")
    identities=set()
    probabilities=[]
    for leg in legs:
        key=tuple(leg.get(k) for k in ("event_id","selection_id"))
        if any(not isinstance(x,str) or not x for x in key) or key in identities:
            raise ValueError("duplicate or missing selection identity")
        identities.add(key)
        p=leg["research_probability"]
        if type(p) not in (int,float) or not math.isfinite(p) or not 0<=p<=1:
            raise ValueError("invalid probability")
        probabilities.append(p)
    low=max(0,sum(probabilities)-len(legs)+1)
    high=min(probabilities)
    decimal=1+(american_odds/100 if american_odds>0 else 100/abs(american_odds))
    return dict(status="HOLD",joint_probability=None,probability_lower=low,
                probability_upper=high,ev_lower=low*decimal-1,ev_upper=high*decimal-1,
                independence_assumed=False,certified=False,wager_stake=0,
                champion_001_modified=False)


def all_win_bounds(probabilities):
    """Frechet bounds for marginal probabilities on ONE common outcome space.

    Bounds are necessary, not sufficient, for a fitted joint distribution.
    They provide no evidence that the marginals themselves are accurate.
    """
    if not isinstance(probabilities, list) or not 1 <= len(probabilities) <= 25:
        raise ValueError("invalid marginal count")
    if any(type(p) not in (int, float) or not math.isfinite(p)
           or not 0 <= p <= 1 for p in probabilities):
        raise ValueError("invalid marginal probability")
    return max(0., math.fsum(probabilities) - len(probabilities) + 1), min(probabilities)


def review_joint_claim(legs, joint_probability, *, joint_verified=False,
                       settlement_basis=None):
    """Check logical coherence only; external calibration remains mandatory.

    Multi-leg EV requires a common binary all-win versus loss settlement
    contract. Push/void scenarios must not be silently priced as losses.
    The settlement basis is a supplied assertion, not authenticated proof.
    """
    reasons = []
    bounds = None
    if joint_probability is None or joint_verified is not True:
        return {"bounds": None, "reasons": reasons, "coherence_checked": False}
    if len(legs) > 1 and settlement_basis != "common_binary_all_win_or_loss":
        reasons.append("joint_common_binary_settlement_basis_missing")
    if any(leg.get("model_probability_verified") is not True
           or leg.get("model_probability") is None for leg in legs):
        reasons.append("joint_marginal_probability_evidence_incomplete")
    if len(legs) > 1:
        keys = [(leg.get("event_id"), leg.get("selection_id")) for leg in legs]
        if any(any(not isinstance(k, str) or not k.strip() for k in key)
               for key in keys) or len(set(keys)) != len(keys):
            reasons.append("joint_exact_selection_identity_missing_or_duplicate")
        if any(leg.get("probability_basis") != settlement_basis for leg in legs):
            reasons.append("joint_marginal_settlement_basis_mismatch")
    if not reasons:
        bounds = all_win_bounds([leg["model_probability"] for leg in legs])
        if not bounds[0] - 1e-9 <= joint_probability <= bounds[1] + 1e-9:
            reasons.append("joint_probability_outside_frechet_bounds")
    return {"bounds": list(bounds) if bounds is not None else None,
            "reasons": reasons, "coherence_checked": bounds is not None,
            "independent_joint_model_authenticated": False}
