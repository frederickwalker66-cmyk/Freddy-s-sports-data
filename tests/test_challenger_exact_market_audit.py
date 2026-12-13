import copy
from datetime import datetime, timezone, timedelta
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from challenger_exact_market_audit import audit, connect, log_forecast, grade_forecast, digest, identity

NOW=datetime(2026,12,12,20,tzinfo=timezone.utc)
def leg(event="1", p=.7):
    base=dict(event_id=event,market="moneyline",contract="fullgame_overtime",selection_id="home",line=None,start_utc=(NOW+timedelta(hours=1)).isoformat())
    return dict(base,roster_review="review_attested",
        opening=dict(base,snapshot_utc=(NOW-timedelta(hours=3)).isoformat(),sportsbook="DraftKings",quote_kind="opening",american_odds=-110,source_sha256="a"*64),
        current=dict(base,snapshot_utc=(NOW-timedelta(minutes=2)).isoformat(),sportsbook="DraftKings",quote_kind="current",american_odds=-120,source_sha256="b"*64),
        forecast=dict(base,snapshot_utc=(NOW-timedelta(minutes=3)).isoformat(),model_id="Champion-001",probability_source="native_independent_pregame",calibration_sha256="c"*64,model_artifact_sha256="d"*64,source_sha256="e"*64,probability=p))

class ExactAudit(unittest.TestCase):
    def test_empty(self):
        r=audit([],now=NOW)
        self.assertEqual(r["status"],"HOLD")
        self.assertIsNone(r["verified_joint_probability"])
    def test_ev_and_weakest(self):
        r=audit([leg(),leg("2",.6)],now=NOW)
        self.assertAlmostEqual(r["legs"][0]["research_ev"],.7*(1+100/120)-1)
        self.assertEqual(r["weakest_leg_index"],1)
        self.assertEqual(r["certified_positive_ev_bets"],0)
        self.assertIsNone(r["joint_ev_research_only"])
    def test_exact_identity(self):
        x=leg()
        x["forecast"]["selection_id"]="away"
        self.assertIsNone(audit([x],now=NOW)["legs"][0]["research_ev"])
    def test_stale(self):
        x=leg()
        x["current"]["snapshot_utc"]=(NOW-timedelta(minutes=20)).isoformat()
        self.assertIsNone(audit([x],now=NOW)["legs"][0]["research_probability"])
    def test_no_market_substitution(self):
        x=leg()
        x["forecast"]["probability_source"]="market_implied"
        self.assertIsNone(audit([x],now=NOW)["legs"][0]["research_probability"])
    def test_duplicate(self):
        self.assertIn("duplicate_exact_selection",audit([leg(),leg()],now=NOW)["ticket_issues"])
    def test_joint_bound(self):
        xs=[leg(),leg("2",.6)]
        j=dict(probability=.95,settlement_basis="common_binary_all_win_or_loss",leg_digest=digest([identity(x) for x in xs]),dependence_model_sha256="f"*64,holdout_calibration_sha256="a"*64)
        self.assertIsNone(audit(xs,300,j,now=NOW)["joint_ev_research_only"])
        j["probability"]=.4
        self.assertAlmostEqual(audit(xs,300,j,now=NOW)["joint_ev_research_only"],.6)
    def test_ledger_rejects_repository_ancestor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/".git").mkdir()
            (root/"nested").mkdir()
            path=root/"nested"/"private.db"
            with self.assertRaisesRegex(ValueError, "private ledger must be outside Git repository"):
                connect(path)
            self.assertFalse(path.exists())

    def test_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"private.db"
            x=leg()
            # Give the SQLite roundtrip a simulated non-repository temp root.
            # Some sandboxes mount .git sentinels on physical temp ancestors;
            # the separate test above executes the real production guard.
            checkout_markers={parent/".git" for parent in Path(tmp).resolve().parents}
            real_exists=Path.exists
            def fixture_exists(candidate):
                return False if candidate in checkout_markers else real_exists(candidate)
            with patch.object(Path, "exists", fixture_exists), \
                 patch("challenger_exact_market_audit.datetime") as clock:
                clock.now.return_value=NOW
                k=log_forecast(path,x)
                self.assertEqual(k,log_forecast(path,x))
                changed=copy.deepcopy(x)
                changed["forecast"]["probability"]=.8
                with self.assertRaises(ValueError):
                    log_forecast(path,changed)
                outcome={field:x.get(field) for field in ("event_id","market","contract","selection_id","line","start_utc")}
                outcome.update(observed_at_utc=(NOW+timedelta(hours=4)).isoformat(),status="final",settlement="win",source_sha256="a"*64)
                with self.assertRaises(ValueError):
                    grade_forecast(path,k,outcome)
                clock.now.return_value=NOW+timedelta(hours=5)
                self.assertAlmostEqual(grade_forecast(path,k,outcome)["brier"],.09)
                outcome["settlement"]="loss"
                with self.assertRaises(ValueError):
                    grade_forecast(path,k,outcome)
