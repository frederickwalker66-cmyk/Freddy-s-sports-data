"""Synthetic fixture tests only; never access API or spend credits."""
import copy
import unittest
from scripts.dunkapi_nba_history import candidate, timestamp

def fixture():
    return {
        "game_id": "synthetic-1", "status": "final", "season_type": "regular",
        "starts_at": "2026-11-03T01:00:00Z",
        "home": {"score": 110}, "away": {"score": 105},
        "books": [{"provider": "DraftKings", "captured_at": "2026-11-03T00:55:00Z",
                   "home_ml_close": -125, "away_ml_close": 105,
                   "home_spread_close": -1.5, "spread_home_odds": -110,
                   "spread_away_odds": -110, "total_close": 220.5,
                   "over_odds": -110, "under_odds": -110}]
    }

class DunkAPITest(unittest.TestCase):
    def test_valid_candidate_not_certified(self):
        self.assertEqual(candidate(fixture())["qualification"], "candidate_only_independent_review_required")

    def test_invalid_capture_times(self):
        for value in (None, "2026-11-03T01:00:00Z", "2026-11-03T01:01:00Z", "2026-11-03T00:55:00", "bad"):
            with self.subTest(value=value):
                g = fixture()
                g["books"][0]["captured_at"] = value
                self.assertIsNone(candidate(g))

    def test_missing_or_invalid_prices(self):
        for key, value in (("home_ml_close", None), ("away_ml_close", 99), ("total_close", 0), ("over_odds", float("nan")), ("spread_home_odds", True)):
            with self.subTest(key=key):
                g = fixture()
                g["books"][0][key] = value
                self.assertIsNone(candidate(g))

    def test_non_draftkings(self):
        g = fixture()
        g["books"][0]["provider"] = "Other"
        self.assertIsNone(candidate(g))

    def test_duplicate_book(self):
        g = fixture()
        g["books"].append(copy.deepcopy(g["books"][0]))
        self.assertIsNone(candidate(g))

    def test_nonfinal_or_nonregular(self):
        for key, value in (("status", "scheduled"), ("season_type", "preseason")):
            g = fixture()
            g[key] = value
            self.assertIsNone(candidate(g))

    def test_ties_and_invalid_scores(self):
        for score in (110, -1, None, True):
            g = fixture()
            g["away"]["score"] = score
            self.assertIsNone(candidate(g))

    def test_timezone_equivalence(self):
        self.assertEqual(timestamp("2026-11-03T01:00:00Z"), timestamp("2026-11-02T20:00:00-05:00"))

if __name__ == "__main__":
    unittest.main()
