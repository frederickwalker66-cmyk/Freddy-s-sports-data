import hashlib
import hmac
import sqlite3
import unittest
from datetime import datetime, timezone
from v9_durable_market_ledger import (append_forecast, canonical, grade_forecast, init_market_tables)

FK, OK = b"f"*32, b"o"*32
NOW = datetime(2026, 1, 4, tzinfo=timezone.utc)

def sign(e, key):
    return {"evidence": e, "signature_sha256": hmac.new(key, canonical(e).encode(), hashlib.sha256).hexdigest()}

def forecast(market, side, line, stats=None):
    e = dict(sport="nba", event_id="e1", home_team_id="h", away_team_id="a",
             model_id="research-test", model_artifact_sha256="a"*64, run_id="r1",
             settlement_rule_id="test-full-game", sportsbook="DraftKings", period="full_game",
             verifier_id="forecast-test", market=market, side=side, line=line,
             probability=.6, probability_basis="conditional_on_nonpush_nonvoid", odds_american=-110,
             forecast_utc="2026-01-01T18:00:00Z", attested_utc="2026-01-01T18:00:01Z",
             event_start_utc="2026-01-01T19:00:00Z",
             features={k: dict(sha256="b"*64, source_id=k,
                 published_utc="2026-01-01T17:59:00Z", observed_utc="2026-01-01T17:59:30Z")
                 for k in ("schedule","roster","injuries","form_l5_l10","rest","odds")})
    if stats:
        e.update(player_id="p1", stats=stats)
    return e

def result(fid):
    return dict(forecast_id=fid, verifier_id="outcome-test", event_id="e1",
        event_start_utc="2026-01-01T19:00:00Z", home_team_id="h", away_team_id="a",
        settlement_rule_id="test-full-game", source_sha256="c"*64, source_id="test-box",
        final_utc="2026-01-01T22:00:00Z", observed_utc="2026-01-03T20:00:00Z",
        attested_utc="2026-01-03T20:01:00Z", status="final", home_score=110, away_score=100,
        player_id="p1", played=True, player_stats={"PTS":20,"REB":10,"AST":5})

class MarketLedgerTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        init_market_tables(self.db)

    def put(self,e):
        return append_forecast(self.db,sign(e,FK),forecast_key=FK,now=NOW)

    def settle(self,fid,o):
        return grade_forecast(self.db,fid,sign(o,OK),forecast_key=FK,outcome_key=OK,now=NOW)

    def test_market_grades(self):
        for market,side,line,stats,expected in [
            ("spread","home",-10,None,"PUSH"),("spread","away",9.5,None,"LOSS"),
            ("total","over",209.5,None,"WIN"),("total","under",210,None,"PUSH"),
            ("prop","under",20.5,["PTS"],"WIN"),
            ("combo","over",34.5,["PTS","REB","AST"],"WIN")]:
            with self.subTest(market=market,side=side,line=line):
                fid=self.put(forecast(market,side,line,stats))
                self.assertEqual(self.settle(fid,result(fid)),expected)

    def test_first_forecast_immutable(self):
        e=forecast("total","over",209.5)
        fid=self.put(e)
        self.assertEqual(self.put(e),fid)
        e["probability"]=.7
        with self.assertRaises(ValueError): self.put(e)

    def test_leakage_and_missing_evidence(self):
        e=forecast("total","over",209.5)
        e["features"]["rest"]["observed_utc"]="2026-01-01T20:00:00Z"
        with self.assertRaises(ValueError): self.put(e)
        e=forecast("total","over",209.5)
        del e["features"]["injuries"]
        with self.assertRaises(ValueError): self.put(e)

    def test_forged_signature(self):
        e=forecast("total","over",209.5)
        with self.assertRaises(ValueError):
            append_forecast(self.db,sign(e,OK),forecast_key=FK,now=NOW)

    def test_separate_outcome_verifier_and_maturity(self):
        fid=self.put(forecast("prop","over",19.5,["PTS"]))
        o=result(fid)
        with self.assertRaises(ValueError):
            grade_forecast(self.db,fid,sign(o,FK),forecast_key=FK,outcome_key=FK,now=NOW)
        o["attested_utc"]="2026-01-02T20:00:00Z"
        with self.assertRaises(ValueError): self.settle(fid,o)

    def test_dnp_and_void(self):
        fid=self.put(forecast("prop","over",19.5,["PTS"]))
        o=result(fid); o["played"]=False
        with self.assertRaises(ValueError): self.settle(fid,o)
        o.update(status="void",void_reason="DNP",settlement_receipt_id="test-rule")
        self.assertEqual(self.settle(fid,o),"VOID")


class PrivateIntakeTests(unittest.TestCase):
    def setUp(self):
        from v9_market_receipt_intake import sync_private
        self.sync = sync_private
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE legacy (value TEXT)")
        self.db.execute("INSERT INTO legacy VALUES ('preserved')")
        self.db.commit()

    def run_batch(self, forecasts, outcomes):
        return self.sync(self.db, forecasts, outcomes, forecast_key=FK, outcome_key=OK, now=NOW)

    def test_atomic_ingestion_and_replay(self):
        from v9_durable_market_ledger import market_id
        e = forecast("combo","over",34.5,["PTS","REB","AST"])
        f, o = sign(e,FK), sign(result(market_id(e)),OK)
        first = self.run_batch([f],[o])
        self.assertEqual((first["new_forecasts"],first["new_grades"]),(1,1))
        self.assertEqual(first["market_counts"]["combo"]["win"],1)
        replay = self.run_batch([f],[o])
        self.assertEqual((replay["new_forecasts"],replay["new_grades"]),(0,0))
        self.assertEqual(self.db.execute("SELECT value FROM legacy").fetchone()[0],"preserved")

    def test_rollback_on_bad_outcome(self):
        from v9_durable_market_ledger import market_id
        self.run_batch([],[])
        e = forecast("spread","home",-5.5)
        with self.assertRaises(ValueError):
            self.run_batch([sign(e,FK)],[sign(result(market_id(e)),FK)])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM nba_market_forecasts").fetchone()[0],0)

    def test_empty_batch_and_missing_keys(self):
        self.assertEqual(self.run_batch([],[])["new_grades"],0)
        with self.assertRaises(ValueError):
            self.sync(self.db, [], [], forecast_key=FK, outcome_key=FK, now=NOW)


class PrivateScorecardTests(unittest.TestCase):
    def test_integration_counts_and_small_sample_hold(self):
        from v9_market_receipt_intake import sync_private
        from v9_durable_market_ledger import market_id
        with sqlite3.connect(":memory:") as db:
            e=forecast("combo","over",34.5,["PTS","REB","AST"])
            r=sync_private(db,[sign(e,FK)],[sign(result(market_id(e)),OK)],
                           forecast_key=FK,outcome_key=OK,now=NOW)
            s=r["research_scorecards"]["market_scorecards"][0]
            self.assertEqual((s["market"],s["wins"],s["binary_sample"]),("combo",1,1))
            self.assertIsNone(s["brier"])
            self.assertIsNone(s["flat_unit_research_roi"])
            self.assertEqual(s["status"],"HOLD")
            self.assertFalse(r["research_scorecards"]["training_promotion"])

    def test_tampered_grade_rejected_and_empty_batch_holds(self):
        from v9_market_receipt_intake import sync_private
        from v9_durable_market_ledger import market_id
        with sqlite3.connect(":memory:") as db:
            empty=sync_private(db,[],[],forecast_key=FK,outcome_key=OK,now=NOW)
            self.assertEqual(empty["research_scorecards"]["market_scorecards"],[])
            e=forecast("total","over",209.5)
            sync_private(db,[sign(e,FK)],[sign(result(market_id(e)),OK)],
                         forecast_key=FK,outcome_key=OK,now=NOW)
            db.execute("UPDATE nba_market_grades SET grade='LOSS'")
            db.commit()
            with self.assertRaises(ValueError):
                sync_private(db,[],[],forecast_key=FK,outcome_key=OK,now=NOW)


class PrivateCalibrationBridgeTests(unittest.TestCase):
    RK = b"r"*32

    def setUp(self):
        from v9_durable_market_ledger import market_id, receipt_hash
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        init_market_tables(self.db)
        e = forecast("combo", "over", 34.5, ["PTS","REB","AST"])
        e["model_id"] = "challenger-001-nba-combo-test"
        self.f = sign(e, FK)
        self.fid = append_forecast(self.db, self.f, forecast_key=FK, now=NOW)
        self.g = sign(result(self.fid), OK)
        grade_forecast(self.db, self.fid, self.g, forecast_key=FK, outcome_key=OK, now=NOW)
        from v9_private_calibration_bridge import REVIEW_FLAGS
        self.r = dict(review_type="native_challenger_oos_market_review_v1",
                      forecast_id=self.fid, verifier_id="separate-reviewer",
                      forecast_receipt_sha256=receipt_hash(self.f),
                      outcome_receipt_sha256=receipt_hash(self.g),
                      model_artifact_sha256=e["model_artifact_sha256"],
                      probability_source="native_challenger_model",
                      attested_utc="2026-01-03T21:00:00Z",
                      **{k: True for k in REVIEW_FLAGS})

    def review(self, rows=None, key=None):
        from v9_private_calibration_bridge import review_rows
        return review_rows(self.db, [sign(self.r, self.RK)] if rows is None else rows,
                           forecast_key=FK, outcome_key=OK,
                           review_key=self.RK if key is None else key, now=NOW)

    def test_exact_scope_and_late_review_time(self):
        rows, excluded = self.review()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["market_identity"]["line"], 34.5)
        self.assertEqual(rows[0]["market_identity"]["stats"], ["PTS","REB","AST"])
        self.assertEqual(rows[0]["outcome_verified_at_utc"], self.r["attested_utc"])
        self.assertEqual(excluded["push_void"], 0)

    def test_unreviewed_and_single_row_cannot_fit(self):
        from v9_private_calibration_bridge import fit_reviewed_private
        for reviews in ([], [sign(self.r, self.RK)]):
            report, artifacts = fit_reviewed_private(self.db, reviews, forecast_key=FK,
                outcome_key=OK, review_key=self.RK, now=NOW)
            self.assertFalse(artifacts)
            self.assertFalse(report["training_promotion"])

    def test_wrong_receipt_or_early_review_rejected(self):
        self.r["forecast_receipt_sha256"] = "a"*64
        with self.assertRaises(ValueError):
            self.review()
        from v9_durable_market_ledger import receipt_hash
        self.r["forecast_receipt_sha256"] = receipt_hash(self.f)
        self.r["attested_utc"] = "2026-01-02T12:00:00Z"
        with self.assertRaises(ValueError):
            self.review()

    def test_same_key_or_reviewer_rejected(self):
        with self.assertRaises(ValueError):
            self.review(key=FK)
        self.r["verifier_id"] = "forecast-test"
        with self.assertRaises(ValueError):
            self.review()

    def test_missing_oos_flag_or_duplicate_review_rejected(self):
        self.r["model_training_excludes_holdout"] = False
        with self.assertRaises(ValueError):
            self.review()
        self.r["model_training_excludes_holdout"] = True
        with self.assertRaises(ValueError):
            self.review([sign(self.r,self.RK), sign(self.r,self.RK)])
