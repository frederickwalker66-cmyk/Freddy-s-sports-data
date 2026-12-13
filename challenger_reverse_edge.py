"""Research screening, not proof of sharp action."""
from challenger_prospective_outcome_validation import instant
from datetime import timedelta
import math

def reverse_edge(opening, current, splits, now):
    keys=("event_id","market","contract","selection_id","sportsbook")
    identity=tuple(current.get(k) for k in keys)
    if any(not isinstance(x,str) or not x for x in identity) or identity[-1]!="DraftKings":
        raise ValueError("missing market identity")
    if any(tuple(x.get(k) for k in keys)!=identity for x in (opening,splits)):
        raise ValueError("market mismatch")
    if current["market"] not in ("spread","total"):
        raise ValueError("unsupported movement convention")
    sides = ("spread",) if current["market"] == "spread" else ("over","under")
    if current.get("side") not in sides or opening.get("side")!=current["side"]:
        raise ValueError("side mismatch")
    a,b,c=map(instant,(opening["snapshot_utc"],current["snapshot_utc"],splits["snapshot_utc"]))
    if not a<b<=now<instant(current["start_utc"]) or not now-timedelta(minutes=15)<=b or abs(c-b)>timedelta(minutes=5) or c>now:
        raise ValueError("unsynchronized evidence")
    old,new,tickets,handle=opening["line"],current["line"],splits["ticket_fraction"],splits["handle_fraction"]
    if any(type(x) not in (int,float) or not math.isfinite(x) for x in (old,new,tickets,handle)) or not 0<=tickets<=1 or not 0<=handle<=1:
        raise ValueError("invalid values")
    # Signed spread or under threshold falling makes selection harder;
    # over threshold rising makes selection harder.
    harder=(new>old if current["side"]=="over" else new<old)
    return dict(status="HOLD",reverse_candidate=harder and tickets<.5 and handle>tickets,
                handle_ticket_gap=handle-tickets,injury_context_verified=False,
                use="context_only", can_authorize_pick=False, expected_value=None,
                certified=False,champion_001_modified=False)
