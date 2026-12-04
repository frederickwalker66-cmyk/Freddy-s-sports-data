import unittest
from datetime import datetime, timezone, timedelta
from challenger_joint_parlay import parlay_bounds
from v8_nba_training_intake import market_feature_review

class PrecisionTests(unittest.TestCase):
    def test_bounds(self):
        legs=[dict(event_id="a",selection_id="x",research_probability=.8),
              dict(event_id="a",selection_id="y",research_probability=.7)]
        result=parlay_bounds(legs,100)
        self.assertAlmostEqual(result["probability_lower"],.5)
        self.assertAlmostEqual(result["probability_upper"],.7)
        self.assertIsNone(result["joint_probability"])
        self.assertEqual(result["status"],"HOLD")
        with self.assertRaises(ValueError):
            parlay_bounds([legs[0],legs[0]],100)
    def test_future_gate(self):
        now=datetime.now(timezone.utc)
        row=dict(league="nba",market="spread",postgame_ticket=False,
                 snapshot_utc=now.isoformat(),start_utc=(now+timedelta(hours=1)).isoformat(),
                 features=dict(pregame_margin=1,rest=1,availability=1))
        self.assertEqual(market_feature_review([row],now,prospective=True)["counts"]["spread_schema_screened"],1)
        self.assertEqual(market_feature_review([row],now)["counts"]["rejected"],1)
