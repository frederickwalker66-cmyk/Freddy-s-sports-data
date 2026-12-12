"""Same-game dependence diagnostics for existing Challenger-001; never certifies a parlay."""
import math
import random
from challenger_prospective_outcome_validation import instant
from challenger_sportsdataio_ingestion_trust import reject_untrusted_quantitative_evidence


def review_ticket_quote(quote, keys, event, snapshot):
    """Review-attested combined DraftKings price only; no joint probability or EV."""
    def hold(reason):
        return {"status":"HOLD","blocker":reason,"break_even":None}
    if not isinstance(quote,dict):
        return hold("missing_combined_ticket_quote")
    try:
        reject_untrusted_quantitative_evidence(quote)
    except ValueError:
        return hold("untrusted_quantitative_quote")
    if quote.get("sportsbook")!="DraftKings" or quote.get("event_id")!=event:
        return hold("ticket_sportsbook_or_event_mismatch")
    contracts=quote.get("contract_keys")
    if (not isinstance(contracts,list) or any(not isinstance(k,str) for k in contracts)
            or len(contracts)!=len(keys) or set(contracts)!=set(keys)):
        return hold("ticket_contract_mismatch")
    digest=quote.get("quote_sha256")
    if (not isinstance(digest,str) or len(digest)!=64
            or any(c not in "0123456789abcdef" for c in digest)
            or quote.get("combined_price_reviewed") is not True
            or quote.get("settlement_terms_reviewed") is not True):
        return hold("missing_quote_or_settlement_review")
    try:
        captured=instant(quote["captured_at_utc"])
        start=instant(quote["event_start_utc"])
        if not captured<=snapshot<start or (snapshot-captured).total_seconds()>900:
            return hold("stale_or_nonpregame_quote")
    except (ValueError,TypeError,KeyError,OverflowError):
        return hold("invalid_quote_time")
    odds=quote.get("american_odds")
    if type(odds) is not int or not 100<=abs(odds)<=100000:
        return hold("invalid_combined_odds")
    if quote.get("price_kind") not in ("unboosted","effective_boosted"):
        return hold("unknown_boost_treatment")
    if quote["price_kind"]=="effective_boosted" and quote.get("boost_eligibility_reviewed") is not True:
        return hold("boost_eligibility_unreviewed")
    decimal=1+(odds/100 if odds>0 else 100/abs(odds))
    return {"status":"REVIEW_ATTESTED_ONLY","american_odds":odds,
            "decimal_odds":decimal,"break_even":1/decimal,
            "price_kind":quote["price_kind"],"independently_authenticated":False,
            "joint_ev":None,"boost_changes_probability":False}


def dependence_diagnostics(vectors, keys):
    """Matched historical binary outcomes only; no causal or forward claims."""
    n=len(vectors)
    all_hit=sum(all(v) for v in vectors)
    marginal=[sum(v[i] for v in vectors)/n for i in range(len(keys))]
    pairs=[]
    for i in range(len(keys)):
        for j in range(i+1,len(keys)):
            joint=sum(v[i] and v[j] for v in vectors)/n
            a,b=marginal[i],marginal[j]
            denom=math.sqrt(a*(1-a)*b*(1-b))
            pairs.append({"legs":[keys[i],keys[j]],"joint_hit_rate":joint,
                          "phi":(joint-a*b)/denom if denom else None})
    removal=[]
    for i,key in enumerate(keys):
        without=sum(all(x for j,x in enumerate(v) if j!=i) for v in vectors)
        removal.append({"leg":key,"historical_marginal_hit_rate":marginal[i],
                        "sole_failure_count":without-all_hit,
                        "historical_rate_without_leg":without/n,
                        "historical_rate_change":(without-all_hit)/n})
    removal.sort(key=lambda x:(-x["sole_failure_count"],x["historical_marginal_hit_rate"],x["leg"]))
    return {"pairwise_binary_dependence":pairs,"leave_one_out":removal,
            "sample_size":n,"historical_only":True,"replacement_ticket_ev":None,
            "repricing_required_for_any_leg_change":True}


def review_joint(legs, matched_history, snapshot_utc, *, quote=None):
    """Require identical historical event alignment and exact leg definitions.

    Resample complete settled outcome vectors, never independent leg draws.
    Historical joint frequency is not a calibrated current-ticket probability.
    """
    snapshot=instant(snapshot_utc)
    if not isinstance(legs,list) or not 2<=len(legs)<=8:
        raise ValueError("two to eight legs required")
    for leg in legs:
        reject_untrusted_quantitative_evidence(leg)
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
    out["ticket_quote"]=review_ticket_quote(quote,keys,target,snapshot)
    out["joint_ev"]=None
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
        try:
            reject_untrusted_quantitative_evidence(row)
        except ValueError:
            continue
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
    out.update(dependence_diagnostics(vectors,keys))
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
