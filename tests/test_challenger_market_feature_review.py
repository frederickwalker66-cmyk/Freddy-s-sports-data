import unittest
from datetime import datetime, timezone
from v8_nba_training_intake import market_feature_review

class MarketReviewTests(unittest.TestCase):
    def test_screen_and_quarantine(self):
        now = datetime(2026, 12, 1, tzinfo=timezone.utc)
        row = dict(league="nba", market="total", snapshot_utc="2026-11-30T18:00:00Z",
                   start_utc="2026-11-30T19:00:00Z", postgame_ticket=False,
                   features=dict(pace=100, offensive_efficiency=110,
                                 defensive_efficiency=112, scoring_variance=12))
        report = market_feature_review([row, dict(row, features={}),
            dict(row, postgame_ticket=True), dict(row, snapshot_utc=row["start_utc"]),
            dict(row, features=dict(row["features"], pace=float("nan")))], now)
        self.assertEqual(report["counts"]["total_schema_screened"], 1)
        self.assertEqual(report["counts"]["rejected"], 4)
        self.assertEqual(report["training_rows_released"], 0)
        self.assertEqual(report["status"], "HOLD")

    def test_empty(self):
        report = market_feature_review([], datetime.now(timezone.utc))
        self.assertEqual(report["independently_qualified"], 0)
        self.assertFalse(report["champion_001_modified"])
