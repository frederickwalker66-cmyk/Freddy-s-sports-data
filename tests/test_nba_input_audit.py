import tempfile
import unittest
from pathlib import Path
import json
from datetime import datetime, timedelta, timezone
from research.nba_input_audit import audit

class NBAInputAuditTests(unittest.TestCase):
    def test_missing_inputs_hold_without_certification(self):
        with tempfile.TemporaryDirectory() as d:
            result = audit(Path(d))
            self.assertEqual(result["status"], "HOLD")
            self.assertEqual(len(result["blockers"]), 3)
            self.assertEqual(result["certified_take_count"], 0)
            self.assertFalse(result["champion_001_modified"])

    def test_empty_history_and_expired_candidate_are_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); inp=root/"prediction_input"; inp.mkdir()
            (inp/"qualified_nba_history.jsonl").write_text("\\n")
            (inp/"challenger_nba_model.json").write_text(json.dumps({"lane":"Challenger-001","champion_001_modified":False}))
            (inp/"nba_future_candidate.json").write_text(json.dumps({"event_id":"past","start_utc":(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()}))
            result=audit(root)
            self.assertIn("qualified_history",result["blockers"])
            self.assertIn("future_candidate",result["blockers"])
            self.assertEqual(result["status"],"HOLD")

if __name__ == "__main__":
    unittest.main()
