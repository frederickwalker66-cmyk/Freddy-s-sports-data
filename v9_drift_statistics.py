"""Exploratory Brier drift inference; no certification or automatic retraining."""
from collections import defaultdict
from random import Random

def assess(baseline, recent):
    def clusters(rows):
        groups = defaultdict(list)
        for r in rows:
            groups[r["date_et"]].append((r["p"]-r["y"])**2)
        return [(sum(v),len(v)) for _,v in sorted(groups.items())]
    if len(baseline)<500 or len(recent)<100:
        return {"status":"HOLD_INSUFFICIENT_EVIDENCE"}
    if max(r["start"] for r in baseline)>=min(r["start"] for r in recent):
        return {"status":"HOLD_NONCHRONOLOGICAL"}
    if {r["date_et"] for r in baseline}&{r["date_et"] for r in recent}:
        return {"status":"HOLD_OVERLAPPING_DATES"}
    if len({r["version"] for r in baseline+recent})!=1:
        return {"status":"HOLD_MIXED_VERSIONS"}
    a,b=clusters(baseline),clusters(recent)
    if min(len(a),len(b))<20:
        return {"status":"HOLD_INSUFFICIENT_DATE_CLUSTERS"}
    rng=Random(20261130)
    def sample(groups):
        drawn=rng.choices(groups,k=len(groups))
        return sum(x for x,n in drawn)/sum(n for x,n in drawn)
    delta=sorted(sample(b)-sample(a) for _ in range(2000))
    lo,hi=delta[50],delta[1949]
    return {"status":"EXPLORATORY_DETERIORATION" if lo>0 else "DETERIORATION_NOT_ESTABLISHED",
            "brier_delta_approximate_95pct_ci":[lo,hi],
            "baseline_dates":len(a),"recent_dates":len(b),
            "bootstrap_replicates":2000,"certified":False,
            "limitations":"Within-date clustering only; repeated monitoring and cross-date dependence not adjusted."}
