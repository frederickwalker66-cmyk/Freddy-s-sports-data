"""Regression checks for scheduled refresh and research-only recalibration."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

class UpdateScheduleTests(unittest.TestCase):
    def test_official_refresh_already_runs_daily(self):
        workflow = (ROOT / ".github/workflows/refresh-nba-mlb-evidence.yml").read_text()
        self.assertIn("0 16,20,23 * * *", workflow)
        self.assertIn("official_source_refresh.py --outdir official_sources", workflow)
        self.assertIn("champion_001_modified", workflow)

    def test_challenger_training_weekly_and_on_demand(self):
        workflow = (ROOT / ".github/workflows/option-b-nba-training.yml").read_text()
        self.assertIn("25 12 * * 0", workflow)
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("holdout_excluded_from_coefficients", workflow)
        self.assertIn("qualified_for_real_money_wagers", workflow)
        self.assertIn("champion_001_modified", workflow)
        self.assertIn("nba-reviewed-history", workflow)

if __name__ == "__main__":
    unittest.main()
