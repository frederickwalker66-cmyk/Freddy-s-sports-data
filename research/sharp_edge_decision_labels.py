"""Display decisions only for the exact independently verified market."""
from math import isclose

from scripts.certify_sharp_edge import evaluate, parse_time

VALID = frozenset({"TAKE", "HOLD", "PASS"})


def classify(selection, *, credentials=None, now=None):
    """The verification key comes from the host, never from a submitted row."""
    if not isinstance(selection, dict):
        raise TypeError("selection must be a mapping")
    if selection.get("decision") == "PASS":
        return {"decision": "PASS", "reason": "Rejected by research filters"}
    hold = {"decision": "HOLD", "reason": "Independent source/model/EV certification incomplete"}
    candidate = selection.get("signed_candidate")
    if not credentials or not isinstance(candidate, dict):
        return hold
    try:
        verdict = evaluate(candidate, now=now, **credentials)
    except (ValueError, TypeError, AttributeError, OverflowError, RecursionError):
        return dict(hold, reason="Invalid signed candidate")
    if verdict["decision"] == "HOLD":
        return dict(hold, reason=", ".join(verdict["reasons"]))
    evidence = candidate["odds_attestation"]["payload"]
    # This adapter covers only NFL markets. NBA has separate workload gates.
    if selection.get("sport") != "nfl" or selection.get("market_id") not in (
            "point_spread", "player_anytime_touchdown", "player_rushing_attempts"):
        return hold
    fields = ("sport", "event_id", "market_id", "selection_id", "selection",
              "sportsbook", "side")
    if selection["market_id"].startswith("player_"):
        fields += ("person_id",)
    if (any(selection.get(k) != evidence.get(k) for k in fields)
            or selection.get("quote_id") != evidence.get("checkout_receipt_id")
            or parse_time(selection.get("quote_utc")) != parse_time(evidence.get("observed_at"))
            or parse_time(selection.get("event_start_utc")) != parse_time(evidence.get("event_start"))):
        return dict(hold, reason="Receipt does not match selection")
    line = selection.get("line")
    odds = selection.get("american_odds")
    if (type(odds) is not int or not 100 <= abs(odds) <= 1000000
            or type(line) not in (int, float) or line != evidence["line"]):
        return dict(hold, reason="Receipt does not match price or line")
    price = 1 + (odds / 100 if odds > 0 else 100 / abs(odds))
    if not isclose(price, evidence["decimal_odds"], rel_tol=0, abs_tol=1e-6):
        return dict(hold, reason="Checkout price changed")
    if verdict["decision"] == "PASS":
        return {"decision": "PASS", "reason": "Non-positive expected value"}
    return {"decision": "TAKE", "reason": "Signed exact-market evidence verified",
            "champion_001_probability_percent": verdict["model_probability_percent"],
            "verified_ev_percent": verdict["ev_percent"],
            "probability_basis": verdict.get("probability_basis", "binary")}


def label_board(selections, *, credentials=None, now=None):
    if not isinstance(selections, list):
        raise TypeError("selections must be a list")
    rows = []
    for item in selections:
        verdict = classify(item, credentials=credentials, now=now)
        # Never propagate caller-supplied readiness, EV, or visual labels.
        row = {k: item[k] for k in ("selection", "selection_id", "market_id", "event_id",
               "sport", "sportsbook", "line", "american_odds", "side", "person_id") if k in item}
        rows.append({**row, **verdict, "certified": verdict["decision"] == "TAKE"})
    return rows
