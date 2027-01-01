"""Offline adapter regression checks; no network and no paid API."""
import importlib.util
import sys
import json
import tempfile
import unittest
from pathlib import Path

MODULE=Path(__file__).resolve().parents[1]/"split_existing_sharpapi.py"
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
spec=importlib.util.spec_from_file_location("split_existing_sharpapi",MODULE)
adapter=importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)

def sample(**updates):
    row={"league":"nba","record_type":"pregame_odds_observation",
         "sportsbook":"DraftKings","source":"sharpapi_rest","certified_prediction":False,
         "model_probability":None,"timestamp":"2026-12-25T18:55:00Z",
         "recorded_at":"2026-12-25T19:00:00Z",
         "event_start_time":"2026-12-25T20:00:00Z","is_live":False,
         "event_id":"test1","market_type":"moneyline","selection":"home","odds_american":-110}
    row.update(updates)
    return row

class AdapterTests(unittest.TestCase):
    def run_split(self,rows):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            src=root/"sharpapi_dk_20261225T190000Z.jsonl"
            original="".join(json.dumps(r)+"\n" for r in rows)
            src.write_text(original)
            try:
                report=adapter.split(src,root/"snapshots")
                result={p.name:[json.loads(x) for x in p.read_text().splitlines()] for p in (root/"snapshots").glob("*.jsonl")}
            except ValueError:
                report=None;result={}
            self.assertEqual(src.read_text(),original)
            return report,result
    def test_valid_nba(self):
        report,files=self.run_split([sample()])
        self.assertEqual(report["sport_rows"],{"nba":1})
        self.assertIn("nba_20261225T190000Z.jsonl",files)
    def test_two_sports_isolated(self):
        report,files=self.run_split([sample(),sample(league="nfl",event_id="test2")])
        self.assertEqual(report["sport_rows"],{"nba":1,"nfl":1})
        self.assertEqual(files["nfl_20261225T190000Z.jsonl"][0]["league"],"nfl")
    def test_other_book_rejected(self):
        report,_=self.run_split([sample(sportsbook="other")])
        self.assertIsNone(report)
    def test_live_rejected(self):
        report,_=self.run_split([sample(is_live=True)])
        self.assertIsNone(report)
    def test_post_start_rejected(self):
        report,_=self.run_split([sample(recorded_at="2026-12-25T20:01:00Z")])
        self.assertIsNone(report)
    def test_stale_rejected(self):
        report,_=self.run_split([sample(timestamp="2026-12-25T18:00:00Z")])
        self.assertIsNone(report)
    def test_missing_event_rejected(self):
        report,_=self.run_split([sample(event_id=None)])
        self.assertIsNone(report)
    def test_bad_price_rejected(self):
        report,_=self.run_split([sample(odds_american=-50)])
        self.assertIsNone(report)
if __name__=="__main__":unittest.main()
