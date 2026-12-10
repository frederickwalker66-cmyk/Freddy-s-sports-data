from datetime import date, datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from challenger_nba_prior_bytes_audit import audit
from historical_outcomes import collect
from test_historical_source_receipt_timing import response


class NbaPriorBytesAudit(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.raw = (json.dumps(response(), indent=4) + "\n").encode()

    def capture(self, payload=None, raw=None):
        return collect(
            ("nba",), 1, date(2026, 10, 28), pause_seconds=0,
            clock=lambda: datetime(2026, 10, 29, 19, tzinfo=timezone.utc),
            nba_original_dir=self.root,
            original_fetcher=lambda _: (payload or response(), self.raw if raw is None else raw),
        )

    def test_exact_bytes_roundtrip(self):
        rows, stats = self.capture()
        receipts = stats["nba_original_scoreboard_receipts"]
        self.assertEqual(len(rows), 1)
        self.assertEqual((self.root / "2026-10-28.json").read_bytes(), self.raw)
        report = audit([], rows, receipts, self.root)
        self.assertEqual(report["nba_historical_score_rows_replayed"], 1)
        self.assertEqual(report["qualified_training_rows"], 0)
        self.assertFalse(report["champion_001_modified"])

    def test_reject_response_not_matching_parsed_content(self):
        rows, stats = self.capture(raw=b'{"events":[]}')
        self.assertFalse(rows)
        self.assertEqual(stats["by_league"]["nba"]["days_failed"], 1)
        self.assertFalse(stats["nba_original_scoreboard_receipts"])

    def test_reject_changed_derived_row(self):
        rows, stats = self.capture()
        rows[0]["home_score"] += 1
        with self.assertRaisesRegex(ValueError, "do not exactly replay"):
            audit([], rows, stats["nba_original_scoreboard_receipts"], self.root)

    def test_reject_changed_bytes_even_if_json_same(self):
        rows, stats = self.capture()
        (self.root / "2026-10-28.json").write_bytes(self.raw + b" ")
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            audit([], rows, stats["nba_original_scoreboard_receipts"], self.root)

    def test_failed_fetch_not_a_receipt_and_not_training(self):
        report = audit([], [], [], self.root)
        self.assertEqual(report["status"], "no_complete_nba_prior_form")
        self.assertEqual(report["qualified_training_rows"], 0)


if __name__ == "__main__":
    unittest.main()
