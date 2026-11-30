import tempfile
import unittest
from pathlib import Path
from research.bplus_readiness import report

class TestBplusReadiness(unittest.TestCase):
    def test_missing_inputs_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            result = report(Path(directory))
        self.assertEqual(result["status"], "HOLD")
        self.assertEqual(result["certified_take_count"], 0)
        self.assertFalse(result["champion_001_modified"])
        self.assertEqual(len(result["remaining_blockers"]), 5)
    def test_components_are_not_certification(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for path in ["research/nba_historical_ingestion.py", "challenger_nba_probability.py", ".github/workflows/nba-production-odds-preflight.yml", "research/universal_sharp_edge_board.py", "research/nba_prospective_accuracy.py"]:
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("installed")
            result = report(root)
        self.assertTrue(all(result["existing_components"].values()))
        self.assertEqual(result["status"], "HOLD")
        self.assertEqual(result["certified_take_count"], 0)
if __name__ == "__main__":
    unittest.main()
