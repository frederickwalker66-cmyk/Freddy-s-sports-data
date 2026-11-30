import unittest
from research.sharpapi_historical_espn_gate import verify

ROW = {"espn_event_id": "401", "home_team": "Boston Celtics",
       "away_team": "New York Knicks", "tipoff_utc": "2026-11-12T00:00:00+00:00"}
EVENT = {"id": "401", "date": "2026-11-12T00:00:00Z", "competitions": [
    {"competitors": [
        {"homeAway": "home", "team": {"displayName": "Boston Celtics"}},
        {"homeAway": "away", "team": {"displayName": "New York Knicks"}}]}]}

class HistoricalESPNTests(unittest.TestCase):
    def test_exact_identity_is_not_a_bet(self):
        r = verify({"matches": [ROW]}, lambda date: ({"events": [EVENT]}, "2026-11-30T14:00:00Z"))
        self.assertEqual(r["historical_espn_verified_rows"], 1)
        self.assertEqual(r["certified_bets"], 0)
        self.assertEqual(r["matches"][0]["decision"], "HOLD_PRICE_UNVERIFIED")

    def test_mismatch_does_not_promote(self):
        wrong = dict(EVENT, id="402")
        r = verify({"matches": [ROW]}, lambda date: ({"events": [wrong]}, "2026-11-30T14:00:00Z"))
        self.assertEqual(r["historical_espn_verified_rows"], 0)

    def test_missing_source_fails_closed(self):
        def missing(date):
            raise OSError("unavailable")
        r = verify({"matches": [ROW]}, missing)
        self.assertEqual(r["historical_espn_verified_rows"], 0)
        self.assertEqual(r["source_errors_by_date"]["2026-11-12"], "OSError")

if __name__ == "__main__":
    unittest.main()
