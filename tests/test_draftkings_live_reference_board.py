import tempfile
import unittest
from pathlib import Path
from research.draftkings_live_reference_board import build

class TestDraftKingsLiveReferenceBoard(unittest.TestCase):
    def test_empty_archive_is_hold(self):
        with tempfile.TemporaryDirectory() as directory:
            report = build(Path(directory))
        self.assertEqual(report["status"], "NO_FRESH_DRAFTKINGS_REFERENCES_HOLD")
        self.assertEqual(report["live_lines"], [])
        self.assertFalse(report["draftkings_checkout_verified"])
        self.assertFalse(report["line_movement_verified"])
        self.assertEqual(report["certified_take_count"], 0)
        self.assertFalse(report["champion_001_modified"])
if __name__ == "__main__":
    unittest.main()
