"""One real scheduled NBA moneyline research gate, with no fabricated model or odds.

Philadelphia 76ers at Houston Rockets, 2026-11-28 20:30 America/New_York.
Only validates the existing Challenger-001 model availability gate.
"""
import unittest
from datetime import datetime, timezone
from challenger_nba_probability import train_engine, score_future_event


class OneRealNBAMoneylineGate(unittest.TestCase):
    def test_philadelphia_at_houston_moneyline_is_hold_without_native_model(self):
        matchup = {
            "league": "nba",
            "event_id": "nba-2026-11-28-phi-at-hou",
            "away_team": "Philadelphia 76ers",
            "home_team": "Houston Rockets",
            "market_type": "moneyline",
            "selection_type": "home",
            "start_utc": "2026-11-29T01:30:00+00:00",
            "odds_american": None,
            "draftkings_market_verified": False,
        }
        report, model = train_engine([], as_of=datetime(2026, 11, 28, 21, 0, tzinfo=timezone.utc))
        self.assertEqual(report["result"], "blocked_no_qualified_nba_training_data")
        self.assertIsNone(model)
        self.assertEqual(report["certified_challenger_001_predictions"], 0)
        self.assertEqual(report["automated_bets_placed"], 0)
        self.assertFalse(report["champion_001_modified"])
        self.assertIsNone(matchup["odds_american"])
        with self.assertRaises((TypeError, ValueError, AttributeError)):
            score_future_event(model, matchup, now=datetime(2026, 11, 28, 21, 0, tzinfo=timezone.utc))


if __name__ == "__main__":
    unittest.main()
