"""Offline adapter regression tests; no API access."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from import_collector_snapshots import convert

class CollectorAdapterTests(unittest.TestCase):
    def test_splits_valid_and_quarantines_invalid(self):
        base={"record_type":"pregame_odds_observation","sportsbook":"draftkings","source":"sharpapi_rest","certified_prediction":False,"model_probability":None,
              "is_live":False,"event_start_time":"2026-12-25T20:00:00Z",
              "timestamp":"2026-12-25T19:30:00Z",
              "recorded_at":"2026-12-25T19:31:00Z",
              "event_id":"a","market_type":"moneyline","selection":"home","odds_american":-110}
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);src=root/"sharpapi_dk_test.jsonl"
            nba=dict(base,league="nba")
            nfl=dict(base,league="nfl")
            bad=dict(base,league="nba",is_live=True)
            src.write_text("\n".join(map(json.dumps,[nba,nfl,bad]))+"\n")
            result=convert(src,root/"snapshots")
            self.assertEqual(result["accepted"],2)
            self.assertEqual(result["rejected"],1)
            self.assertEqual(len(result["created"]),2)
            self.assertTrue((root/"snapshots"/"nba_test.jsonl").exists())
            self.assertTrue((root/"snapshots"/"nfl_test.jsonl").exists())
            self.assertEqual(result["certified_takes"],0)
    def test_refuses_non_collector_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"untrusted.jsonl";p.write_text("{}\n")
            with self.assertRaises(ValueError):convert(p,Path(tmp)/"out")
if __name__=="__main__":unittest.main()
