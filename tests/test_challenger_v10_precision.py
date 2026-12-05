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

    def test_alternate_ev_filter(self):
        from unittest.mock import patch
        from challenger_alternate_optimizer import rank_alternates
        base=dict(event_id="a",market="spread",contract="home",selection_id="x")
        rows=[dict(base,line=-3.5),dict(base,line=-4.5)]
        with patch("challenger_alternate_optimizer.score_future_market", side_effect=[
            dict(research_ev=-.01,research_probability=.5),
            dict(research_ev=.02,research_probability=.55)]):
            result=rank_alternates({},rows)
        self.assertEqual(len(result["ranked"]),1)
        self.assertEqual(result["rejected"][0]["decision"],"PASS")
        self.assertEqual(result["status"],"HOLD")
        self.assertEqual(result["wager_stake"],0)
