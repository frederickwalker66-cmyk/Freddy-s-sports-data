"""Offline crosswalk safety regression tests."""
import unittest
from datetime import datetime, timezone
from research.sharpapi_forward_odds_crosswalk import crosswalk


class CrosswalkTests(unittest.TestCase):
    def setUp(self):
        self.forecast = {
            "espn_event_id": "123", "original_home_team": "Home",
            "original_away_team": "Away",
            "original_tipoff_utc": "2026-11-30T00:00:00+00:00",
            "original_forecast_utc": "2026-11-29T19:00:00+00:00",
            "grade_status": "GRADED_ESPN_PUBLISHED_FINAL_RESEARCH_ONLY",
            "original_model_home_win_probability": .55,
        }
        self.quote = {
            "league": "nba", "market_type": "moneyline",
            "sportsbook": "draftkings", "is_player_prop": False,
            "is_alternate_line": False, "home_team": "Home",
            "away_team": "Away", "event_start_time": "2026-11-30T00:00:00Z",
            "timestamp": "2026-11-29T20:00:00Z",
            "selection": "Home", "odds_american": -110,
            "event_id": "provider-456", "source": "sharpapi_rest",
        }

    def test_candidate_is_never_certified(self):
        rows = crosswalk([self.forecast], [self.quote])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["quote_timing"], "AFTER_FORECAST")
        self.assertFalse(rows[0]["event_identity_independently_verified"])
        self.assertFalse(rows[0]["sportsbook_price_executable_verified"])
        self.assertFalse(rows[0]["research_roi_eligible"])
        self.assertFalse(rows[0]["certified_ev_eligible"])
        self.assertTrue(rows[0]["decision"].startswith("HOLD"))

    def test_post_tipoff_quote_rejected(self):
        q = dict(self.quote, timestamp="2026-11-30T00:01:00Z")
        self.assertEqual(crosswalk([self.forecast], [q]), [])

    def test_wrong_market_or_game_rejected(self):
        for field, value in [("market_type", "spread"), ("home_team", "Other"),
                             ("selection", "Other"), ("sportsbook", "other")]:
            with self.subTest(field=field):
                self.assertEqual(crosswalk([self.forecast], [dict(self.quote, **{field: value})]), [])


if __name__ == "__main__":
    unittest.main()
