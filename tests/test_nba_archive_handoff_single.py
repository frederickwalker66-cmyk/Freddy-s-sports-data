"""Single forward-only evidence-to-training safety test.

Confirms archived research-only NBA rows cannot silently become qualified
Challenger-001 training input. No live feeds, wagers, or Champion writes.
"""
import json
import tempfile
import unittest
from pathlib import Path
from research.nba_historical_ingestion import ingest


class ArchivedEvidenceHandoffTest(unittest.TestCase):
    def test_unverified_archived_row_never_enters_training(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "nba_historical_candidates.jsonl"
            qualified = root / "qualified_nba_history.jsonl"
            report_path = root / "ingestion_report.json"
            source.write_text(json.dumps({
                "league": "nba",
                "selection_type": "home",
                "event_id": "archived-research-unverified",
                "qualified_for_challenger_backtest": False
            }) + "\n")
            report = ingest(source, qualified, report_path)
            self.assertEqual(report["rows_received"], 1)
            self.assertEqual(report["review_attested_rows"], 0)
            self.assertEqual(qualified.read_text(), "")
            self.assertEqual(report["certified_takes"], 0)
            self.assertFalse(report["champion_001_modified"])
            self.assertTrue(report_path.exists())


if __name__ == "__main__":
    unittest.main()
