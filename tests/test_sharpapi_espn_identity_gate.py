import unittest
from research.sharpapi_espn_identity_gate import verify_candidates


class IdentityGateTests(unittest.TestCase):
    def setUp(self):
        self.candidate = {"matches": [{
            "provider_event_id": "p1", "espn_event_id": "123",
            "home_team": "Home", "away_team": "Away",
            "tipoff_utc": "2026-12-01T00:00:00+00:00",
            "sportsbook_price_executable_verified": False
        }]}
        self.schedule = {"events": [{
            "event_id": "p1", "league": "nba", "espn_event_id": "123",
            "home_team": "Home", "away_team": "Away",
            "start_utc": "2026-12-01T00:00:00Z",
            "source_url": "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard",
            "espn_observed_at_utc": "2026-11-30T12:00:00Z"
        }]}

    def test_matching_independent_schedule_never_certifies_price(self):
        report = verify_candidates(self.candidate, self.schedule)
        self.assertEqual(report["schedule_corroborated_rows"], 1)
        self.assertFalse(report["matches"][0]["sportsbook_price_executable_verified"])
        self.assertFalse(report["matches"][0]["research_roi_eligible"])
        self.assertEqual(report["certified_bets"], 0)

    def test_wrong_espn_id_stays_hold(self):
        self.schedule["events"][0]["espn_event_id"] = "999"
        report = verify_candidates(self.candidate, self.schedule)
        self.assertEqual(report["schedule_corroborated_rows"], 0)

    def test_ambiguous_provider_id_stays_hold(self):
        self.schedule["events"].append(dict(self.schedule["events"][0]))
        report = verify_candidates(self.candidate, self.schedule)
        self.assertEqual(report["schedule_corroborated_rows"], 0)


if __name__ == "__main__":
    unittest.main()
