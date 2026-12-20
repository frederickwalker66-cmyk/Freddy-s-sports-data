"""Scenario sensitivity checks; synthetic test fixtures only."""
from copy import deepcopy
from datetime import datetime, timezone
from research.nba_player_rotation import VERSION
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
            "event_id": "example-event", "person_id": "example-player", "team_id": "example-team",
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

        roles = {"example-player": "bench", "p1": "starter", "p2": "starter",
                 "p3": "starter", "p4": "starter", "p5": "starter",
                 "p6": "out", "p7": "bench"}
        current = dict(roles, p5="out", p6="bench", p7="bench")
        current["example-player"] = "starter"
        def rotation(event, start, as_of, digest, roster):
            return {"event_id": event, "team_id": "example-team", "start_utc": start,
                    "as_of_utc": as_of, "source_sha256": digest*64,
                    "rotation_coverage_reviewed": True,
                    "rotation": [{"person_id": k, "role": v} for k,v in roster.items()]}
        self.row["nba_rotation_evidence"] = {
            "version": VERSION,
            "current": rotation("example-event", self.row["start_utc"],
                                "2026-12-11T23:47:00Z", "c", current),
            "reference": rotation("example-reference", "2026-12-10T00:00:00Z",
                                  "2026-12-09T23:50:00Z", "d", roles),
        }
        for key in ("player_readiness_evidence", "player_scenario_evidence"):
            self.row[key]["rotation_snapshot_sha256"] = "c"*64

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

    def test_exposes_role_change_and_teammate_absences_without_manual_boost(self):
        rotation = self.review(self.row)["rotation_review"]
        self.assertEqual(rotation["reference_role"], "bench")
        self.assertEqual(rotation["current_role"], "starter")
        self.assertEqual(rotation["teammates_newly_out"], 1)
        self.assertEqual(rotation["teammates_returning"], 1)
        self.assertEqual(rotation["minutes_scenarios"], {"low": 28, "base": 32, "high": 36})
        self.assertFalse(rotation["probability_replaced"])

    def test_late_lineup_invalidates_old_minutes(self):
        row = deepcopy(self.row)
        row["nba_rotation_evidence"]["current"]["as_of_utc"] = "2026-12-11T23:52:00Z"
        out = self.review(row)
        self.assertEqual(out["blocker"], "minutes_or_usage_projection_needs_current_lineup")
        self.assertNotIn("scenario_research_scores", out)

    def test_usage_projection_must_reference_same_lineup(self):
        row = deepcopy(self.row)
        row["player_scenario_evidence"]["rotation_snapshot_sha256"] = "f"*64
        self.assertEqual(self.review(row)["blocker"], "minutes_or_usage_projection_needs_current_lineup")

    def test_missing_unknown_or_future_lineup_not_filled_in(self):
        for case in ("missing", "scope", "future", "uncertain"):
            with self.subTest(case=case):
                row = deepcopy(self.row)
                rotation = row["nba_rotation_evidence"]["current"]
                if case == "missing":
                    del row["nba_rotation_evidence"]
                elif case == "scope":
                    rotation["rotation"].pop()
                elif case == "future":
                    rotation["as_of_utc"] = row["start_utc"]
                else:
                    rotation["rotation"][-1]["role"] = "questionable"
                self.assertEqual(self.review(row)["status"], "HOLD")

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
