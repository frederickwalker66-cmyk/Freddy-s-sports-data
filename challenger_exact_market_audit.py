"""Exact-market pregame repair: research-only screening and local shadow ledger.
Caller assertions and source digests are NOT independent authentication.
No new prediction engine, no paid requests, no wagers.
"""
import argparse
from datetime import datetime, timezone, timedelta
import hashlib
import json
import math
from pathlib import Path
import sqlite3

from challenger_prospective_outcome_validation import instant
from challenger_joint_parlay import all_win_bounds

KEYS = ("event_id", "market", "contract", "selection_id")
MARKETS = {"moneyline", "spread", "total", "player_prop", "player_combo"}

def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()

def valid_hash(v):
    return isinstance(v, str) and len(v) == 64 and all(c in "0123456789abcdef" for c in v)

def prob(v):
    return type(v) in (int, float) and math.isfinite(v) and 0 < v < 1

def decimal(v):
    if type(v) is not int or abs(v) < 100:
        raise ValueError("invalid American price")
    return 1 + (v / 100 if v > 0 else 100 / -v)

def identity(row):
    key = tuple(row.get(k) for k in KEYS)
    if any(not isinstance(k, str) or not k.strip() for k in key) or key[1] not in MARKETS:
        raise ValueError("invalid exact market identity")
    line = row.get("line")
    if key[1] == "moneyline":
        if line is not None:
            raise ValueError("moneyline cannot have threshold")
    elif type(line) not in (int, float) or not math.isfinite(line) or line % 1 != .5:
        raise ValueError("binary half-point contract required")
    person = row.get("person_id")
    if key[1] in ("player_prop", "player_combo"):
        if not isinstance(person, str) or not person.strip():
            raise ValueError("player identifier required")
    elif person is not None:
        raise ValueError("unexpected player identifier")
    return key + (line, person)

def screen_leg(leg, now):
    """Exact-price comparison, no inference from market odds or hit rates."""
    issues = []
    result = {"decision": "HOLD", "research_probability": None, "research_ev": None}
    try:
        key = identity(leg)
        opening, current, forecast = (leg[k] for k in ("opening", "current", "forecast"))
        # Opening can have a different handicap, but must be the same selection/contract.
        oldkey, newkey, pkey = map(identity, (opening, current, forecast))
        if oldkey[:4] != key[:4] or oldkey[5] != key[5] or newkey != key or pkey != key:
            raise ValueError("exact selection or contract mismatch")
        start = instant(leg["start_utc"])
        if any(instant(x["start_utc"]) != start for x in (opening,current,forecast)):
            raise ValueError("start mismatch")
        a,b,c = (instant(x["snapshot_utc"]) for x in (opening,current,forecast))
        if not a < b <= now < start or not now-timedelta(minutes=15) <= min(b,c) <= max(b,c) <= now:
            raise ValueError("stale, future, or post-tip evidence")
        if any(x.get("sportsbook") != "DraftKings" for x in (opening,current)):
            raise ValueError("not DraftKings")
        if opening.get("quote_kind") != "opening" or current.get("quote_kind") != "current":
            raise ValueError("opening/current identity absent")
        if not all(valid_hash(x.get("source_sha256")) for x in (opening,current,forecast)):
            raise ValueError("source receipt hash missing")
        if opening["source_sha256"] == current["source_sha256"]:
            raise ValueError("distinct quote receipts required")
        decimal(opening["american_odds"])
        d = decimal(current["american_odds"])
        if (forecast.get("model_id") != "Champion-001"
                or forecast.get("probability_source") != "native_independent_pregame"
                or not valid_hash(forecast.get("calibration_sha256"))
                or not valid_hash(forecast.get("model_artifact_sha256"))
                or not prob(forecast.get("probability"))):
            raise ValueError("native calibrated probability evidence missing")
        p = forecast["probability"]
        result.update(research_probability=p, research_ev=p*d-1, break_even=1/d,
                      opening_line=opening.get("line"), current_line=current.get("line"),
                      opening_odds=opening["american_odds"], current_odds=current["american_odds"])
        if p*d <= 1:
            issues.append("nonpositive_indicative_ev")
        if leg.get("roster_review") != "review_attested":
            issues.append("roster_review_missing")
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError) as exc:
        issues.append(str(exc))
    issues.append("independent_receipt_authentication_not_performed")
    result["issues"] = issues
    return result

def audit(legs, ticket_odds=None, joint=None, *, now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or not isinstance(legs,list) or len(legs)>8:
        raise ValueError("aware clock and up to eight legs required")
    rows = [screen_leg(leg, now) for leg in legs]
    issues = []
    keys = []
    for leg in legs:
        try:
            keys.append(identity(leg))
        except (ValueError, TypeError, AttributeError):
            issues.append("invalid_identity")
    if len(set(keys)) != len(keys):
        issues.append("duplicate_exact_selection")
    if len({k[0] for k in keys}) != len(keys):
        issues.append("same_game_dependence_requires_explicit_validation")
    if len({k[5] for k in keys if k[5] is not None}) != len([k for k in keys if k[5] is not None]):
        issues.append("repeated_player_dependence")
    if len(legs)<2:
        issues.append("no_complete_parlay")
    ps = [r["research_probability"] for r in rows]
    bounds = None
    if ps and all(prob(p) for p in ps):
        bounds = all_win_bounds(ps)
    weakest = min(range(len(ps)), key=lambda i: ps[i]) if ps and all(prob(p) for p in ps) else None
    # Explicit joint research claim only; never multiply marginal probabilities.
    joint_ev = None
    if len(legs) >= 2 and isinstance(joint, dict) and bounds is not None and not any(i in issues for i in ("invalid_identity","duplicate_exact_selection")):
        p = joint.get("probability")
        try:
            d = decimal(ticket_odds)
            if (joint.get("settlement_basis") == "common_binary_all_win_or_loss"
                    and joint.get("leg_digest") == digest(keys)
                    and valid_hash(joint.get("dependence_model_sha256"))
                    and valid_hash(joint.get("holdout_calibration_sha256"))
                    and prob(p) and bounds[0] <= p <= bounds[1]):
                joint_ev = p*d-1
                if joint_ev <= 0:
                    issues.append("nonpositive_indicative_joint_ev")
        except (ValueError,TypeError):
            pass
    if joint_ev is None:
        issues.append("joint_probability_and_ticket_price_evidence_missing")
    return {"status":"HOLD", "legs":rows, "ticket_issues":issues,
            "marginal_bounds_research_only":bounds, "weakest_leg_index":weakest,
            "joint_ev_research_only":joint_ev, "verified_joint_probability":None,
            "certified_positive_ev_bets":0, "stake_usd":0,
            "champion_001_modified":False, "independent_authentication":False}

def connect(path):
    path = Path(path).resolve()
    if any((parent / ".git").exists() for parent in (path.parent, *path.parents)):
        raise ValueError("private ledger must be outside Git repository")
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("CREATE TABLE IF NOT EXISTS forecasts (id TEXT PRIMARY KEY, captured TEXT NOT NULL, payload TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS grades (id TEXT PRIMARY KEY REFERENCES forecasts(id), observed TEXT NOT NULL, payload TEXT NOT NULL)")
    return db

def log_forecast(path, leg):
    """Local receipt time, not caller-supplied clock. First exact forecast is retained."""
    now = datetime.now(timezone.utc)
    review = screen_leg(leg, now)
    if review["research_probability"] is None or "roster_review_missing" in review["issues"]:
        raise ValueError("missing structurally reviewed original prediction")
    key = digest(identity(leg))
    payload = json.dumps(leg, sort_keys=True, allow_nan=False)
    with connect(path) as db:
        old = db.execute("SELECT payload FROM forecasts WHERE id=?", (key,)).fetchone()
        if old and old[0] != payload:
            raise ValueError("original forecast already retained")
        db.execute("INSERT OR IGNORE INTO forecasts VALUES (?,?,?)", (key, now.isoformat(),payload))
    return key

def grade_forecast(path, key, outcome):
    """Store exact settlement receipt after event start; unverified research grade only."""
    now = datetime.now(timezone.utc)
    with connect(path) as db:
        row = db.execute("SELECT captured,payload FROM forecasts WHERE id=?", (key,)).fetchone()
        if not row:
            raise ValueError("no original prediction")
        leg = json.loads(row[1])
        start = instant(leg["start_utc"])
        observed = instant(outcome["observed_at_utc"])
        if (identity(outcome) != identity(leg) or instant(outcome["start_utc"]) != start
                or not instant(row[0]) < start < observed <= now
                or outcome.get("status") != "final"
                or outcome.get("settlement") not in ("win","loss","void","push")
                or not valid_hash(outcome.get("source_sha256"))):
            raise ValueError("invalid final exact-market receipt")
        p = leg["forecast"]["probability"]
        s = outcome["settlement"]
        grade = {"receipt":outcome, "brier":(p-(s=="win"))**2 if s in ("win","loss") else None,
                 "independently_verified":False}
        payload = json.dumps(grade,sort_keys=True,allow_nan=False)
        old = db.execute("SELECT payload FROM grades WHERE id=?", (key,)).fetchone()
        if old and old[0] != payload:
            raise ValueError("conflicting grade retained for external review")
        db.execute("INSERT OR IGNORE INTO grades VALUES (?,?,?)",(key,now.isoformat(),payload))
    return grade

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",required=True,help="Private exact-market JSON")
    p.add_argument("--ledger",help="Private local SQLite file; never commit it")
    p.add_argument("--action",choices=("audit","log","grade"),default="audit")
    a = p.parse_args()
    data = json.loads(Path(a.input).read_text())
    if a.action != "audit" and not a.ledger:
        p.error("private ledger required")
    if a.action == "audit":
        result = audit(data["legs"],data.get("ticket_odds"),data.get("joint"))
    elif a.action == "log":
        result = {"forecast_id":log_forecast(a.ledger,data)}
    else:
        result = grade_forecast(a.ledger,data["forecast_id"],data["outcome"])
    print(json.dumps(result,indent=2))

if __name__ == "__main__":
    main()
