"""Additive NBA market research tables in the existing durable SQLite ledger.

Only signed external receipts can enter; keys must be provisioned outside this
repository by separately controlled services. Signatures alone do not establish
source truth or independent custody. No betting or model mutation.
"""
import hashlib
import hmac
import json
import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal

STATS = {"PTS", "REB", "AST", "STL", "BLK", "3PM"}
COMBOS = {("PTS", "REB"), ("PTS", "AST"), ("REB", "AST"),
          ("PTS", "REB", "AST"), ("STL", "BLK")}
FEATURES = {"schedule", "roster", "injuries", "form_l5_l10", "rest", "odds"}

def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)

def instant(s):
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("timezone required")
    return t.astimezone(timezone.utc)

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def digest(s):
    return isinstance(s, str) and len(s) == 64 and all(c in "0123456789abcdef" for c in s)

def verified(envelope, key):
    require(isinstance(key, bytes) and len(key) >= 32, "external verifier key required")
    data = envelope["evidence"]
    sig = hmac.new(key, canonical(data).encode(), hashlib.sha256).hexdigest()
    require(hmac.compare_digest(sig, envelope["signature_sha256"]), "invalid signature")
    require(bool(data["verifier_id"]), "missing verifier identity")
    return data

def init_market_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS nba_market_forecasts (
        forecast_id TEXT PRIMARY KEY, market TEXT NOT NULL, event_id TEXT NOT NULL,
        forecast_utc TEXT NOT NULL, event_start_utc TEXT NOT NULL,
        evidence_json TEXT NOT NULL, receipt_sha256 TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS nba_market_grades (
        forecast_id TEXT PRIMARY KEY REFERENCES nba_market_forecasts(forecast_id),
        grade TEXT NOT NULL CHECK(grade IN ('WIN','LOSS','PUSH','VOID')),
        actual_value TEXT, evidence_json TEXT NOT NULL, receipt_sha256 TEXT NOT NULL)""")

def receipt_hash(envelope):
    return hashlib.sha256(canonical(envelope).encode()).hexdigest()

def market_id(e):
    fields = [e[k] for k in ("event_id", "model_id", "market", "side")]
    fields += [str(Decimal(str(e["line"])).normalize()), e.get("player_id"), sorted(e.get("stats", [])),
               e["settlement_rule_id"], e["sportsbook"]]
    return hashlib.sha256(canonical(fields).encode()).hexdigest()

def append_forecast(db, envelope, *, forecast_key, now=None):
    e = verified(envelope, forecast_key)
    now = now or datetime.now(timezone.utc)
    start, forecast, signed = map(instant, (e["event_start_utc"], e["forecast_utc"], e["attested_utc"]))
    require(forecast <= signed < start and signed <= now, "not a pregame receipt")
    require(e["sport"] == "nba" and e["period"] == "full_game", "unsupported scope")
    require(e["sportsbook"] == "DraftKings", "unsupported sportsbook")
    for k in ("event_id", "home_team_id", "away_team_id", "model_id", "run_id", "settlement_rule_id"):
        require(isinstance(e[k], str) and bool(e[k]), "missing identity")
    require(e["home_team_id"] != e["away_team_id"], "ambiguous teams")
    require(digest(e["model_artifact_sha256"]), "missing model hash")
    require(e["probability_basis"] == "conditional_on_nonpush_nonvoid", "unsupported probability basis")
    p = e["probability"]
    require(type(p) in (float, int) and math.isfinite(p) and 0 < p < 1, "invalid probability")
    odds = e["odds_american"]
    require(type(odds) is int and abs(odds) >= 100, "invalid odds")
    line = Decimal(str(e["line"]))
    require(line.is_finite() and line * 2 == (line * 2).to_integral_value(), "unsupported line")
    market, side, stats = e["market"], e["side"], e.get("stats", [])
    require(isinstance(stats, list) and len(stats) == len(set(stats)), "duplicate stat")
    if market == "spread":
        require(side in ("home", "away") and not stats and not e.get("player_id"), "invalid spread")
    elif market == "total":
        require(side in ("over", "under") and line >= 0 and not stats and not e.get("player_id"), "invalid total")
    elif market in ("prop", "combo"):
        require(side in ("over", "under") and line >= 0 and bool(e.get("player_id")), "invalid player market")
        require((market == "prop" and len(stats) == 1 and stats[0] in STATS)
                or (market == "combo" and tuple(sorted(stats, key=("PTS","REB","AST","STL","BLK","3PM").index)) in COMBOS),
                "unsupported player stat")
    else:
        raise ValueError("unsupported market")
    features = e["features"]
    require(isinstance(features, dict) and FEATURES <= set(features), "missing pregame features")
    for feature in features.values():
        require(digest(feature["sha256"]) and bool(feature["source_id"]), "missing source receipt")
        require(instant(feature["published_utc"]) <= instant(feature["observed_utc"]) <= forecast,
                "feature lookahead")
    require((forecast - instant(features["odds"]["observed_utc"])).total_seconds() <= 120, "stale odds")
    fid = market_id(e)
    existing = db.execute("SELECT receipt_sha256 FROM nba_market_forecasts WHERE forecast_id=?", (fid,)).fetchone()
    if existing:
        require(existing[0] == receipt_hash(envelope), "first forecast already locked; no overwrite")
        return fid
    db.execute("INSERT INTO nba_market_forecasts VALUES(?,?,?,?,?,?,?)",
               (fid, market, e["event_id"], forecast.isoformat(), start.isoformat(),
                canonical(envelope), receipt_hash(envelope)))
    return fid

def grade_forecast(db, forecast_id, envelope, *, forecast_key, outcome_key, now=None):
    require(isinstance(forecast_key, bytes) and len(forecast_key) >= 32
            and isinstance(outcome_key, bytes) and not hmac.compare_digest(forecast_key, outcome_key),
            "separate outcome verifier required")
    o = verified(envelope, outcome_key)
    row = db.execute("SELECT evidence_json FROM nba_market_forecasts WHERE forecast_id=?", (forecast_id,)).fetchone()
    require(row is not None, "unknown forecast")
    saved = json.loads(row[0])
    e = verified(saved, forecast_key)
    require(o["verifier_id"] != e["verifier_id"], "same verifier")
    for k in ("event_id", "event_start_utc", "home_team_id", "away_team_id", "settlement_rule_id"):
        require(o[k] == e[k], "outcome identity mismatch")
    require(o["forecast_id"] == forecast_id and digest(o["source_sha256"]) and bool(o["source_id"]), "unbound outcome")
    now = now or datetime.now(timezone.utc)
    start = instant(e["event_start_utc"])
    require(start < instant(o["final_utc"]) <= instant(o["observed_utc"]) <= instant(o["attested_utc"]) <= now
            and instant(o["attested_utc"]) >= start + timedelta(hours=48), "outcome not mature")
    require(o["status"] in ("final", "void"), "unresolved outcome")
    actual = None
    if o["status"] == "void":
        require(bool(o["void_reason"]) and bool(o["settlement_receipt_id"]), "unverified void")
        grade = "VOID"
    else:
        market, side = e["market"], e["side"]
        line = Decimal(str(e["line"]))
        if market in ("spread", "total"):
            home, away = o["home_score"], o["away_score"]
            require(all(type(x) is int and x >= 0 for x in (home, away)), "invalid final scores")
            require(home != away, "NBA final cannot tie")
            actual = Decimal(home - away if side == "home" else away - home) if market == "spread" else Decimal(home + away)
            delta = actual + line if market == "spread" else (actual - line if side == "over" else line - actual)
        else:
            require(o["player_id"] == e["player_id"] and o["played"] is True, "player outcome unresolved")
            vals = [o["player_stats"][s] for s in e["stats"]]
            require(all(type(x) is int and x >= 0 for x in vals), "invalid player stats")
            actual = Decimal(sum(vals))
            delta = actual - line if side == "over" else line - actual
        grade = "WIN" if delta > 0 else "LOSS" if delta < 0 else "PUSH"
    existing = db.execute("SELECT receipt_sha256 FROM nba_market_grades WHERE forecast_id=?", (forecast_id,)).fetchone()
    if existing:
        require(existing[0] == receipt_hash(envelope), "grade correction requires explicit audit")
        return grade
    db.execute("INSERT INTO nba_market_grades VALUES(?,?,?,?,?)",
               (forecast_id, grade, str(actual) if actual is not None else None, canonical(envelope), receipt_hash(envelope)))
    return grade

def market_counts(db):
    counts = {m: dict(archived=0, win=0, loss=0, push=0, void=0, pending=0)
              for m in ("spread", "total", "prop", "combo")}
    for market, grade, n in db.execute("""SELECT f.market, g.grade, COUNT(*)
        FROM nba_market_forecasts f LEFT JOIN nba_market_grades g
        ON f.forecast_id=g.forecast_id GROUP BY f.market,g.grade"""):
        counts[market]["archived"] += n
        counts[market][grade.lower() if grade else "pending"] += n
    return counts
