"""Per-market provisional research scorecards for the private V9 ledger.
Never treats reported odds as executable or produces release/training approval.
"""
import json
import math
from collections import defaultdict
from v9_durable_market_ledger import verified, receipt_hash, market_id, instant

MIN_SAMPLE = 500
MARKETS = ("spread", "total", "prop", "combo")


def private_scorecards(db, *, forecast_key, outcome_key):
    if forecast_key == outcome_key:
        raise ValueError("independent verifiers required")
    groups = defaultdict(list)
    for fid, market, fjson, fhash, grade, gjson, ghash in db.execute(
        """SELECT f.forecast_id, f.market, f.evidence_json, f.receipt_sha256,
                  g.grade, g.evidence_json, g.receipt_sha256
           FROM nba_market_forecasts f LEFT JOIN nba_market_grades g
           ON f.forecast_id=g.forecast_id ORDER BY f.forecast_utc,f.forecast_id"""
    ):
        f = json.loads(fjson)
        e = verified(f, forecast_key)
        if receipt_hash(f) != fhash or market_id(e) != fid or e["market"] != market:
            raise ValueError("forecast identity or digest mismatch")
        key = (market, e["model_id"], e["model_artifact_sha256"])
        if grade is not None:
            g = json.loads(gjson)
            o = verified(g, outcome_key)
            if (receipt_hash(g) != ghash or o["forecast_id"] != fid
                    or o["verifier_id"] == e["verifier_id"]
                    or any(o[k] != e[k] for k in ("event_id","event_start_utc",
                            "home_team_id","away_team_id","settlement_rule_id"))):
                raise ValueError("outcome identity or digest mismatch")
            # Recompute grade from authenticated evidence rather than trust the SQL grade.
            import sqlite3
            from v9_durable_market_ledger import init_market_tables, append_forecast, grade_forecast
            with sqlite3.connect(":memory:") as check:
                init_market_tables(check)
                test_id = append_forecast(check, f, forecast_key=forecast_key,
                                          now=instant(o["attested_utc"]))
                actual = grade_forecast(check, test_id, g, forecast_key=forecast_key,
                                        outcome_key=outcome_key, now=instant(o["attested_utc"]))
                if actual != grade:
                    raise ValueError("stored grade does not match authenticated receipt")
        groups[key].append((e["probability"], e["odds_american"], grade))
    out = []
    for (market, model, artifact), rows in sorted(groups.items()):
        counts = {k: sum(g == k for _, _, g in rows)
                  for k in ("WIN", "LOSS", "PUSH", "VOID", None)}
        binary = [(p, a, int(g == "WIN")) for p,a,g in rows if g in ("WIN","LOSS")]
        n = len(binary)
        graded = n + counts["PUSH"] + counts["VOID"]
        report = dict(market=market, model_id=model, model_artifact_sha256=artifact,
                      archived=len(rows), wins=counts["WIN"], losses=counts["LOSS"],
                      pushes=counts["PUSH"], voids=counts["VOID"], pending=counts[None],
                      binary_sample=n, graded=graded, minimum_sample=MIN_SAMPLE,
                      sample_threshold_met=n>=MIN_SAMPLE,
                      brier=None, log_loss=None, hit_rate=None,
                      wilson_95pct=None, flat_unit_research_roi=None, clv=None,
                      chronological_holdout_verified=False,
                      source_independence_certified=False, checkout_odds_verified=False,
                      status="HOLD")
        # Small samples remain counts only. All metrics are conditional on non-push/non-void,
        # except descriptive ROI, which uses one hypothetical unit per settled non-void row.
        if n >= MIN_SAMPLE:
            report["brier"] = sum((p-y)**2 for p,_,y in binary)/n
            report["log_loss"] = -sum(math.log(p) if y else math.log1p(-p)
                                      for p,_,y in binary)/n
            hit = counts["WIN"]/n
            report["hit_rate"] = hit
            z = 1.959963984540054
            den = 1+z*z/n
            center = (hit+z*z/(2*n))/den
            half = z*math.sqrt(hit*(1-hit)/n+z*z/(4*n*n))/den
            report["wilson_95pct"] = [max(0,center-half),min(1,center+half)]
            pnl = sum((a/100 if a>0 else 100/abs(a)) if y else -1 for _,a,y in binary)
            report["flat_unit_research_roi"] = pnl/(n+counts["PUSH"])
        out.append(report)
    return {"status":"HOLD", "market_scorecards":out,
            "minimum_binary_sample_per_market_model":MIN_SAMPLE,
            "clv_status":"HOLD_MISSING_INDEPENDENT_CLOSING_QUOTES",
            "training_promotion":False, "champion_001_modified":False,
            "certified_positive_ev_bets":0, "wagers_placed":0}
