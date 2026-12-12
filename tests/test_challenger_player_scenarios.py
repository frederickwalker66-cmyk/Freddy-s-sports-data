"""Scenario sensitivity checks; synthetic test fixtures only."""
from copy import deepcopy
from datetime import datetime, timezone
import unittest
from unittest.mock import patch
from challenger_market_probability import player_scenario_sensitivity, player_readiness_review


class PlayerScenarioTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 11, 23, 55, tzinfo=timezone.utc)
        self.base = {"minutes": 32, "usage": 25,
                     "component_distributions": [20, 8, 5],
                     "covariance": [[9, 1, 0], [1, 4, 0], [0, 0, 4]]}
        self.row = {
            "league": "nba", "market": "player_combo", "contract": "pra_over",
            "event_id": "example-event", "person_id": "example-player",
            "snapshot_utc": "2026-12-11T23:54:00Z",
            "start_utc": "2026-12-12T00:00:00Z", "postgame_ticket": False,
            "features": deepcopy(self.base),
            "player_readiness_evidence": {
                "event_id": "example-event", "person_id": "example-player",
                "source_sha256": "a"*64, "availability": "confirmed_active",
                "availability_checked_at_utc": "2026-12-11T23:45:00Z",
                "minutes_projected_at_utc": "2026-12-11T23:50:00Z",
                "minutes_restriction": "none_confirmed", "rotation_reviewed": True,
                "minutes_low": 28, "minutes_mean": 32, "minutes_high": 36,
            },
            "player_scenario_evidence": {
                "event_id": "example-event", "person_id": "example-player", "contract": "pra_over",
                "source_sha256": "b"*64, "teammate_usage_reviewed": True,
                "as_of_utc": "2026-12-11T23:50:00Z",
                "scenarios": {
                    "low": dict(self.base, minutes=28, usage=23, component_distributions=[16, 6, 4]),
                    "base": deepcopy(self.base),
                    "high": dict(self.base, minutes=36, usage=27, component_distributions=[24, 10, 6]),
                }
            }
        }

    def review(self, row):
        features = {"minutes": 32, "usage": 25, "combo_mean": 33, "combo_variance": 19, "line": 32.5}
        ready = player_readiness_review(row, now=self.now)
        with patch("challenger_market_probability.predict_probability",
                   side_effect=lambda model, x: x["combo_mean"]/100):
            return player_scenario_sensitivity({"fit": {}}, row, features, ready, now=self.now)

    def test_scenarios_use_incumbent_without_probability_substitution(self):
        out = self.review(self.row)
        self.assertEqual(out["status"], "REVIEW_ATTESTED_SENSITIVITY_ONLY")
        self.assertEqual(out["scenario_research_scores"], {"low": .26, "base": .33, "high": .40})
        self.assertFalse(out["baseline_probability_replaced"])
        self.assertIsNone(out["mixture_probability"])
        self.assertFalse(out["calibrated_interval"])

    def test_invalid_scenarios_fail_closed(self):
        for key, value in [("minutes", 29), ("usage", 101), ("covariance", [[1, 9, 0], [9, 1, 0], [0, 0, 1]]),
                           ("unexpected", 1)]:
            with self.subTest(key=key):
                row = deepcopy(self.row)
                row["player_scenario_evidence"]["scenarios"]["low"][key] = value
                self.assertEqual(self.review(row)["status"], "HOLD")

    def test_stale_or_unreviewed_evidence(self):
        for key, value in [("as_of_utc", "2026-12-11T22:00:00Z"),
                           ("teammate_usage_reviewed", False), ("person_id", "other")]:
            row = deepcopy(self.row)
            row["player_scenario_evidence"][key] = value
            self.assertEqual(self.review(row)["status"], "HOLD")

    def test_missing_or_questionable(self):
        row = deepcopy(self.row)
        del row["player_scenario_evidence"]
        self.assertEqual(self.review(row)["status"], "HOLD")
        row = deepcopy(self.row)
        row["player_readiness_evidence"]["availability"] = "questionable"
        self.assertEqual(self.review(row)["status"], "HOLD")


if __name__ == "__main__":
    unittest.main()
