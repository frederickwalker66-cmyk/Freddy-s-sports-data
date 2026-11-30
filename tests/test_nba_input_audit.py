import tempfile
import unittest
from pathlib import Path
from research.nba_input_audit import audit

class NBAInputAuditTests(unittest.TestCase):
    def test_missing_inputs_hold_without_certification(self):
        with tempfile.TemporaryDirectory() as d:
            result = audit(Path(d))
            self.assertEqual(result["status"], "HOLD")
            self.assertEqual(len(result["blockers"]), 3)
            self.assertEqual(result["certified_take_count"], 0)
            self.assertFalse(result["champion_001_modified"])

if __name__ == "__main__":
    unittest.main()
