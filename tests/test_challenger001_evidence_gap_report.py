"""Regression checks for read-only Challenger-001 gap reporting."""
import unittest
from research.challenger001_evidence_gap_report import REQUIREMENTS, summarize

def row():
    evidence = {k: False for k in REQUIREMENTS}
    evidence[REQUIREMENTS[0]] = True
    return {"event_id": "12345", "qualification_status": "HOLD",
            "independent_qualification": False, "bet_ready": False,
            "evidence": evidence,
            "missing": [k for k, v in evidence.items() if not v]}

class GapReportTests(unittest.TestCase):
    def test_counts_and_no_promotion(self):
        report = summarize([row()])
        self.assertEqual(report["candidate_games"], 1)
        self.assertEqual(report["missing_by_requirement"][REQUIREMENTS[0]], 0)
        self.assertEqual(report["missing_by_requirement"][REQUIREMENTS[1]], 1)
        self.assertFalse(report["training_authorized"])

    def test_duplicate_fails_closed(self):
        with self.assertRaises(ValueError):
            summarize([row(), row()])

    def test_promoted_input_fails_closed(self):
        x = row()
        x["bet_ready"] = True
        with self.assertRaises(ValueError):
            summarize([x])

    def test_inconsistent_missing_fails_closed(self):
        x = row()
        x["missing"] = []
        with self.assertRaises(ValueError):
            summarize([x])

if __name__ == "__main__":
    unittest.main()
