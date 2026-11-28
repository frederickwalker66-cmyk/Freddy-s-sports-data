import unittest
from datetime import datetime, timedelta, timezone
from v8_verified_history_adapter import adapt_verified_history, grade_verified_history

NOW = datetime.now(timezone.utc)
def iso(d): return d.isoformat()
def record():
    return dict(source_id="provider-approved-1",game_id="game-1",
                subject_id="team-1",opponent_id="team-2",season="2026",
                event_start_utc=iso(NOW-timedelta(days=3)),
                settled_utc=iso(NOW-timedelta(days=2)),
                verified_at_utc=iso(NOW-timedelta(days=1)),
                final=True,team_points=110,opponent_points=100)
class VerifiedHistoryTests(unittest.TestCase):
    def test_accept_trusted_settled_record_but_hold(self):
        result=grade_verified_history([record()],{"provider-approved-1"},
            subject_id="team-1",opponent_id="team-2",season="2026",
            cutoff=iso(NOW),market="SPREAD",side="TEAM",line=-4.5)
        self.assertEqual(result["windows"]["season"]["wins"],1)
        self.assertEqual(result["decision"],"HOLD")
        self.assertIsNone(result["model_probability"])
    def test_untrusted_rejected(self):
        with self.assertRaisesRegex(ValueError,"untrusted"):
            adapt_verified_history([record()],{"another-provider"},cutoff=iso(NOW))
    def test_duplicate_rejected(self):
        with self.assertRaisesRegex(ValueError,"duplicate"):
            adapt_verified_history([record(),record()],{"provider-approved-1"},cutoff=iso(NOW))
    def test_future_or_late_settlement_rejected(self):
        r=record();r["settled_utc"]=iso(NOW+timedelta(days=1))
        with self.assertRaisesRegex(ValueError,"chronology"):
            adapt_verified_history([r],{"provider-approved-1"},cutoff=iso(NOW))
    def test_missing_receipt_rejected(self):
        r=record();del r["verified_at_utc"]
        with self.assertRaisesRegex(ValueError,"incomplete"):
            adapt_verified_history([r],{"provider-approved-1"},cutoff=iso(NOW))
if __name__=="__main__": unittest.main()
