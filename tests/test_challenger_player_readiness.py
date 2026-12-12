"""Regression tests for research-only player readiness checks."""
from copy import deepcopy
from datetime import datetime, timezone
import unittest
from challenger_market_probability import player_readiness_review


class PlayerReadinessTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 11, 23, 55, tzinfo=timezone.utc)
        self.row = {
            "market": "player_combo", "event_id": "example-event",
            "person_id": "example-player", "snapshot_utc": "2026-12-11T23:54:00Z",
            "start_utc": "2026-12-12T00:00:00Z", "features": {"minutes": 32},
            "player_readiness_evidence": {
                "event_id": "example-event", "person_id": "example-player",
                "source_sha256": "a"*64, "availability": "confirmed_active",
                "availability_checked_at_utc": "2026-12-11T23:45:00Z",
                "minutes_projected_at_utc": "2026-12-11T23:50:00Z",
                "minutes_restriction": "none_confirmed", "rotation_reviewed": True,
                "minutes_low": 28, "minutes_mean": 32, "minutes_high": 36,
            }
        }

    def review(self, row):
        return player_readiness_review(row, now=self.now)

    def test_review_attestation_never_certifies(self):
        result = self.review(self.row)
        self.assertEqual(result["status"], "REVIEW_ATTESTED_ONLY")
        self.assertIsNone(result["shortlist_eligible"])
        self.assertFalse(result["independent_authentication"])

    def test_missing_evidence(self):
        row = deepcopy(self.row)
        del row["player_readiness_evidence"]
        self.assertFalse(self.review(row)["shortlist_eligible"])

    def test_availability_restriction_and_rotation(self):
        for key, value, blocker in [
            ("availability", "questionable", "player_not_confirmed_active"),
            ("minutes_restriction", "unknown", "minutes_restriction_or_uncertainty"),
            ("rotation_reviewed", False, "rotation_not_reviewed"),
            ("person_id", "different-player", "player_readiness_identity_mismatch_person_id"),
            ("availability_checked_at_utc", "2026-12-11T22:00:00Z", "stale_or_invalid_player_availability"),
            ("minutes_projected_at_utc", "2026-12-11T23:56:00Z", "stale_or_invalid_minutes_projection"),
            ("minutes_low", 35, "invalid_minutes_projection_interval"),
            ("minutes_mean", 31, "minutes_feature_projection_mismatch"),
        ]:
            with self.subTest(key=key):
                row = deepcopy(self.row)
                row["player_readiness_evidence"][key] = value
                result = self.review(row)
                self.assertEqual(result["status"], "HOLD")
                self.assertFalse(result["shortlist_eligible"])
                self.assertIn(blocker, result["blockers"])

    def test_game_market_unaffected(self):
        self.assertEqual(self.review({"market": "total"})["status"], "NOT_APPLICABLE")


if __name__ == "__main__":
    unittest.main()
