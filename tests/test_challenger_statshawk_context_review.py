"""Regression check against real captured source bytes; not a performance backtest."""
from pathlib import Path
import unittest
from challenger_statshawk_context_review import audit

ROOT=Path(__file__).resolve().parents[1]/"research_data/nba/statshawk"
DATE="2026-12-11"
EVENT="cst_06h5jk96z1yd35g0sg38pcwqjg"
OBSERVED="2026-12-11T21:36:18Z"


class StatsHawkContextReviewTests(unittest.TestCase):
    def test_actual_source_capture_is_quarantined(self):
        result=audit(ROOT,DATE,EVENT,OBSERVED)
        self.assertEqual(result["schedule_dates_captured"],15)
        self.assertEqual(result["rest_advantage_home_days"],0)
        self.assertAlmostEqual(result["tipoff_interval_advantage_home_hours"],2.5)
        self.assertEqual(result["draftkings_quote_count"],0)
        self.assertEqual(result["status"],"HOLD")
        self.assertFalse(result["qualified_for_training"])
        self.assertFalse(result["bet_ready"])
        for team in result["teams"]:
            self.assertEqual(team["rest_days_calendar"],2)
            self.assertFalse(team["back_to_back"])
            self.assertEqual(team["box_games_reconciled"],6)
            self.assertIsNotNone(team["estimated_def_rating_per_100"])
            self.assertIsNone(team["historical_position_defense"])

    def test_historical_position_review_is_not_defense_certification(self):
        result=audit(ROOT,DATE,EVENT,OBSERVED)
        positions=result["historical_position_source_review"]
        self.assertEqual(positions["matched_player_rows"],10)
        self.assertEqual(positions["games"],2)
        self.assertFalse(positions["training_eligible"])
        self.assertFalse(positions["defender_assignment_verified"])
        self.assertFalse(positions["league_positional_rate_available"])
        self.assertTrue(all(t["historical_position_defense"] is None for t in result["teams"]))
        self.assertFalse(result["bet_ready"])

    def test_posttipoff_capture_rejected(self):
        with self.assertRaises(ValueError):
            audit(ROOT,DATE,EVENT,"2026-12-12T02:00:00Z")


if __name__=="__main__":
    unittest.main()
