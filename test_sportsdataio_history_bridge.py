import unittest
from datetime import datetime, timedelta, timezone
from research.sportsdataio_history_bridge import grade_from_authenticated_history

NOW = datetime.now(timezone.utc)
def iso(x): return x.isoformat()
def envelope():
    return {
        "provider": "SportsDataIO",
        "transport_authenticated": True,
        "record_provenance_verified": True,
        "historical_license_confirmed": True,
        "settled_history_records": [{
            "source_id": "verified-provider-1",
            "game_id": "nba-test-game-1",
            "subject_id": "team-a",
            "opponent_id": "team-b",
            "season": "2026",
            "event_start_utc": iso(NOW - timedelta(days=3)),
            "settled_utc": iso(NOW - timedelta(days=2)),
            "verified_at_utc": iso(NOW - timedelta(days=1)),
            "final": True,
            "team_points": 110,
            "opponent_points": 100,
        }],
    }
def kwargs():
    return dict(trusted_source_ids={"verified-provider-1"},subject_id="team-a",
                opponent_id="team-b",season="2026",cutoff=iso(NOW),
                market="SPREAD",side="TEAM",line=-4.5)

class SportsDataIOHistoryBridgeTests(unittest.TestCase):
    def test_valid_synthetic_envelope_still_hold(self):
        result=grade_from_authenticated_history(envelope(),**kwargs())
        self.assertEqual(result["windows"]["season"]["wins"],1)
        self.assertEqual(result["decision"],"HOLD")
        self.assertFalse(result["certified"])
        self.assertFalse(result["historical_source_authenticated"])
    def test_probe_metadata_cannot_be_graded(self):
        with self.assertRaisesRegex(ValueError,"transport_not_authenticated"):
            grade_from_authenticated_history({"provider":"SportsDataIO","coverage":{}},**kwargs())
    def test_missing_provenance_rejected(self):
        data=envelope();data["record_provenance_verified"]=False
        with self.assertRaisesRegex(ValueError,"record_provenance_unverified"):
            grade_from_authenticated_history(data,**kwargs())
    def test_missing_license_rejected(self):
        data=envelope();data["historical_license_confirmed"]=False
        with self.assertRaisesRegex(ValueError,"historical_license_unverified"):
            grade_from_authenticated_history(data,**kwargs())
    def test_missing_records_rejected(self):
        data=envelope();data["settled_history_records"]=[]
        with self.assertRaisesRegex(ValueError,"settled_history_records_missing"):
            grade_from_authenticated_history(data,**kwargs())
    def test_untrusted_source_rejected(self):
        with self.assertRaisesRegex(ValueError,"untrusted_provider_source"):
            grade_from_authenticated_history(envelope(),**dict(kwargs(),trusted_source_ids={"different-source"}))

if __name__=="__main__": unittest.main()
