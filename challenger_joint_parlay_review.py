"""Same-game dependence diagnostics for existing Challenger-001; never certifies a parlay."""
import math
import random
from challenger_prospective_outcome_validation import instant


def review_joint(legs, matched_history, snapshot_utc):
    """Require identical historical event alignment and exact leg definitions.

    Resample complete settled outcome vectors, never independent leg draws.
    Historical joint frequency is not a calibrated current-ticket probability.
    """
    snapshot=instant(snapshot_utc)
    if not isinstance(legs,list) or not 2<=len(legs)<=8:
        raise ValueError("two to eight legs required")
    keys=[x["contract_key"] for x in legs]
    if len(set(keys))!=len(keys) or any(not isinstance(k,str) or not k for k in keys):
        raise ValueError("duplicate or missing leg contract")
    events={x["event_id"] for x in legs}
    if len(events)!=1 or not next(iter(events)):
        raise ValueError("same-game identity required")
    target=next(iter(events))
    out={"status":"HOLD","leg_count":len(legs),"joint_probability":None,
         "joint_probability_certified":False,"bet_ready":False,"wager_stake":0,
         "champion_001_modified":False,"independence_assumed":False}
    p=[x.get("research_probability") for x in legs]
    if all(type(v) in (int,float) and math.isfinite(v) and 0<=v<=1 for v in p):
        out["conditional_frechet_bounds"]=[max(0.,sum(p)-len(p)+1),min(p)]
        out["bounds_note"]="conditional on supplied marginal probabilities being correct; not a joint forecast"
    else:
        out["conditional_frechet_bounds"]=None
    if not isinstance(matched_history,list) or len(matched_history)>10000:
        raise ValueError("invalid history")
    accepted=[]
    seen=set()
    for row in matched_history:
        eid=row["event_id"]
        if not isinstance(eid,str) or not eid or eid==target or eid in seen:
            raise ValueError("duplicate or target event in history")
        seen.add(eid)
        if row.get("independent_outcome_review") is not True or row.get("exact_contract_alignment_reviewed") is not True:
            continue
        digest=row.get("outcome_snapshot_sha256")
        if not isinstance(digest,str) or len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest):
            continue
        if not instant(row["start_utc"])<instant(row["outcome_verified_at_utc"])<=snapshot:
            continue
        outcomes=row.get("outcomes")
        if not isinstance(outcomes,dict) or set(outcomes)!=set(keys) or any(type(v) is not int or v not in (0,1) for v in outcomes.values()):
            continue
        accepted.append((instant(row["start_utc"]),tuple(outcomes[k] for k in keys)))
    accepted.sort(key=lambda x:x[0])
    out["matched_historical_games"]=len(accepted)
    if len(accepted)<50:
        out["blocker"]="insufficient_aligned_reviewed_joint_history"
        return out
    vectors=[v for _,v in accepted]
    hits=sum(all(v) for v in vectors)
    n=len(vectors)
    rate=hits/n
    # Wilson interval describes historical sample uncertainty, not forecast uncertainty.
    z=1.96
    center=(rate+z*z/(2*n))/(1+z*z/n)
    half=z*math.sqrt(rate*(1-rate)/n+z*z/(4*n*n))/(1+z*z/n)
    rng=random.Random(731001)
    sim=sum(all(v) for v in rng.choices(vectors,k=20000))/20000
    out.update(historical_joint_hit_rate=rate,historical_joint_hits=hits,
               historical_joint_wilson_95=[max(0.,center-half),min(1.,center+half)],
               matched_vector_resample_rate=sim,resamples=20000,
               historical_marginal_hit_rates={k:sum(v[i] for v in vectors)/n for i,k in enumerate(keys)},
               blocker="independent_forward_joint_calibration_and_executable_sgp_quote_required")
    return out
