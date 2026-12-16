"""Only synthetic records, no saved model weights."""
import unittest
from datetime import timedelta
from test_challenger_nba_probability import AS_OF, synthetic_game, next_event, stamp
from research.champion_001_r1 import build, compare, score, VERSION


class Reconstruction(unittest.TestCase):
    def test_no_review_promotion(self):
        rows = [dict(synthetic_game(i), training_eligible=False) for i in range(300)]
        report, artifact = build(rows, AS_OF)
        self.assertEqual(report["submitted_for_validation"], 0)
        self.assertIsNone(artifact)

    def test_independent_price_review(self):
        data = dict(event_id="A", sport="nba", market="moneyline", selection="home",
                    snapshot_utc=stamp(AS_OF), event_start_utc=stamp(AS_OF+timedelta(hours=1)),
                    model_version="synthetic", model_probability=.60, draftkings_odds=-110,
                    draftkings_away_odds=-110)
        result = compare(data, AS_OF)
        self.assertAlmostEqual(result["no_vig_home_probability"], .50)
        self.assertAlmostEqual(result["expected_value_per_dollar"], .6*21/11-1)
        self.assertFalse(result["bet_ready"])
        for change in (dict(model_version="Champion-001"),dict(model_version=VERSION),
                       dict(snapshot_utc=stamp(AS_OF-timedelta(minutes=16))),
                       dict(event_start_utc=stamp(AS_OF)), dict(draftkings_odds=0)):
            with self.assertRaises(ValueError):
                compare(dict(data, **change), AS_OF)

    def test_fit_then_score_and_reject_tampering(self):
        rows = [synthetic_game(i) for i in range(300)]
        report, model = build(rows, AS_OF)
        self.assertIsNotNone(model, report)
        self.assertEqual(report["trainer"]["chronological_train_games"], 240)
        self.assertEqual(report["trainer"]["chronological_holdout_games"], 60)
        event = next_event(model)
        now = AS_OF+timedelta(hours=2)
        pin = report["baseline_sha256"]
        prediction = score(model, pin, event, now)
        self.assertEqual(prediction["model_version"], VERSION)
        self.assertEqual(prediction["wager_stake"], 0)
        self.assertTrue(0 < prediction["research_probability_home_win"] < 1)
        with self.assertRaises(ValueError):
            score(model, pin, dict(event, event_id=rows[-1]["event_id"]), now)
        model["parent_fit"]["fit"]["coefficients"][0] += 1
        with self.assertRaises(ValueError):
            score(model, pin, event, now)
