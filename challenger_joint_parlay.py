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
