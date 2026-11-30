"""Regression tests for external archive reconciliation."""
import unittest
from external_multisport_archive_reconcile import reconcile


def external():
    return {"sport": "nba", "event_id": "401701001", "start_utc": "2026-10-30T23:00:00Z",
            "home": {"team": "Los Angeles Clippers", "score": "102"},
            "away": {"team": "Boston Celtics", "score": "97"}}


def archived():
    return {"league": "nba", "event_id": "401701001", "start_utc": "2026-10-30T23:00:00Z",
            "home_team": "Los Angeles Clippers", "away_team": "Boston Celtics",
            "published_score_only": {"home": 102, "away": 97}}


class ReconciliationTests(unittest.TestCase):
    def test_matching_scores_never_certify_training(self):
        rows, report = reconcile([external()], [archived()])
        self.assertEqual(rows[0]["status"], "published_result_agreement_research_only")
        self.assertEqual(report["qualified_training_records"], 0)
        self.assertFalse(rows[0]["bet_ready"])

    def test_conflicting_score_quarantined(self):
        altered = external()
        altered["home"] = {"team": "Los Angeles Clippers", "score": "103"}
        rows, _ = reconcile([altered], [archived()])
        self.assertEqual(rows[0]["status"], "identity_or_score_conflict_quarantined")

    def test_duplicate_external_event_quarantined(self):
        rows, report = reconcile([external(), external()], [archived()])
        self.assertEqual(rows[0]["status"], "external_duplicate_quarantined")
        self.assertEqual(report["external_duplicate_keys"], 1)

    def test_missing_external_game_is_reported(self):
        rows, _ = reconcile([external()], [{**archived(), "event_id": "401701002"}])
        self.assertEqual(rows[0]["status"], "external_game_missing")

    def test_empty_inputs_fail_closed(self):
        with self.assertRaises(ValueError):
            reconcile([], [archived()])
        with self.assertRaises(ValueError):
            reconcile([external()], [])


if __name__ == "__main__":
    unittest.main()
