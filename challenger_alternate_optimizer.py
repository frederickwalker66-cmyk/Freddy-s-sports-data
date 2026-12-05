"""Research-only alternate line ranking. Never authorizes a wager."""
from challenger_market_probability import score_future_market
from datetime import datetime, timezone

def rank_alternates(model, candidates, now=None):
    now = now or datetime.now(timezone.utc)
    candidates = list(candidates)
    if not candidates:
        return {"status": "HOLD", "ranked": [], "rejected": []}
    if len(candidates)>100:
        raise ValueError("candidate budget exceeded")
    keys = ("event_id", "market", "contract", "selection_id")
    identity = tuple(candidates[0].get(k) for k in keys)
    if any(not isinstance(v,str) or not v.strip() for v in identity):
        raise ValueError("explicit selection identity required")
    if any(tuple(c.get(k) for k in keys)!=identity for c in candidates):
        raise ValueError("compare only identical event and selection contracts")
    ranked, rejected = [], []
    seen = set()
    for candidate in candidates:
        try:
            line = candidate["line"]
            if line in seen:
                raise ValueError("duplicate threshold")
            result = score_future_market(model,candidate,now)
            seen.add(line)
            if result["research_ev"] <= 0:
                rejected.append({"line": line, "reason": "nonpositive research EV", "decision": "PASS"})
                continue
            ranked.append(result)
        except (ValueError, TypeError, KeyError, OverflowError, AttributeError) as exc:
            rejected.append({"line": candidate.get("line"), "reason": str(exc)})
    ranked.sort(key=lambda x: (-x["research_ev"], -x["research_probability"]))
    return {"status":"HOLD","ranked":ranked,"rejected":rejected,
            "research_only":True,"certified_predictions":0,
            "champion_001_modified":False,"wager_stake":0}
