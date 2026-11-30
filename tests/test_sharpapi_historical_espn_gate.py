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

    def test_previous_utc_date_event_is_verified(self):
        # ESPN may index an evening ET game under the preceding local date.
        def fetch(date):
            return ({"events": [EVENT] if date == "2026-11-11" else []},
                    "2026-11-30T14:00:00Z")
        r = verify({"matches": [ROW]}, fetch)
        self.assertEqual(r["historical_espn_verified_rows"], 1)
        self.assertIn("20261111", r["matches"][0]["historical_espn_source_url"])
        self.assertEqual(r["certified_bets"], 0)

    def test_duplicate_event_across_dates_is_not_double_counted(self):
        r = verify({"matches": [ROW]},
                   lambda date: ({"events": [EVENT]}, "2026-11-30T14:00:00Z"))
        self.assertEqual(r["historical_espn_verified_rows"], 1)
        self.assertEqual(r["reason_counts"]["verified_exact_identity"], 1)

    def test_mismatch_reason_is_explicit(self):
        wrong = dict(EVENT, date="2026-11-12T01:00:00Z")
        r = verify({"matches": [ROW]},
                   lambda date: ({"events": [wrong]}, "2026-11-30T14:00:00Z"))
        self.assertEqual(r["reason_counts"]["event_id_found_but_team_or_tipoff_mismatch"], 1)
        self.assertEqual(r["certified_bets"], 0)

if __name__ == "__main__":
    unittest.main()
