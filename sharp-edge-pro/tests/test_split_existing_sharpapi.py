"""Offline contract tests for the existing SharpAPI archive splitter."""
import importlib.util
import sys
import json
from pathlib import Path
import tempfile
import unittest

SCRIPT=Path(__file__).resolve().parents[1]/"split_existing_sharpapi.py"
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
spec=importlib.util.spec_from_file_location("split_existing_sharpapi",SCRIPT)
mod=importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

def quote(league="nba",**changes):
    row={"league":league,"record_type":"pregame_odds_observation",
         "sportsbook":"DraftKings","source":"sharpapi_rest",
         "certified_prediction":False,"model_probability":None,
         "timestamp":"2026-12-25T19:50:00Z","recorded_at":"2026-12-25T19:55:00Z",
         "event_start_time":"2026-12-25T20:00:00Z",
         "is_live":False,"event_id":"event1","odds_american":-110,
         "market_type":"moneyline","selection":"home"}
    row.update(changes)
    return row

class SplitArchiveTests(unittest.TestCase):
    def process(self,rows):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            source=root/"sharpapi_dk_20261225T195500Z.jsonl"
            original="".join(json.dumps(x)+"\n" for x in rows)
            source.write_text(original)
            dest=root/"snapshots"
            result=mod.split(source,dest)
            self.assertEqual(source.read_text(),original)
            files={p.name:[json.loads(line) for line in p.read_text().splitlines()]
                   for p in dest.glob("*.jsonl")}
            return result,files
    def test_split_two_sports_without_cross_contamination(self):
        result,files=self.process([quote("nba"),quote("nfl",event_id="event2")])
        self.assertEqual(result["sport_rows"],{"nba":1,"nfl":1})
        self.assertEqual(set(files),{"nba_20261225T195500Z.jsonl","nfl_20261225T195500Z.jsonl"})
        self.assertEqual(files["nba_20261225T195500Z.jsonl"][0]["league"],"nba")
        self.assertEqual(files["nfl_20261225T195500Z.jsonl"][0]["league"],"nfl")
    def test_reject_non_dk_and_live(self):
        result,files=self.process([quote(),quote(sportsbook="Other"),quote(is_live=True)])
        self.assertEqual(result["rejected_rows"],2)
        self.assertEqual(sum(map(len,files.values())),1)
    def test_reject_stale_or_post_start(self):
        result,files=self.process([quote(),quote(timestamp="2026-12-25T19:00:00Z"),
                                   quote(recorded_at="2026-12-25T20:01:00Z")])
        self.assertEqual(result["rejected_rows"],2)
        self.assertEqual(sum(map(len,files.values())),1)
    def test_reject_non_numeric_odds_and_missing_provenance(self):
        result,files=self.process([quote(),quote(odds_american="bad"),quote(source="unknown")])
        self.assertEqual(result["rejected_rows"],2)
        self.assertEqual(sum(map(len,files.values())),1)
    def test_no_valid_rows_fails_closed(self):
        with self.assertRaises(ValueError):
            self.process([quote(sportsbook="Other")])
    def test_all_eight_leagues_are_isolated(self):
        result,files=self.process([quote(s,event_id=s) for s in mod.SPORTS])
        self.assertEqual(len(result["sport_rows"]),8)
        self.assertEqual(len(files),8)
        self.assertTrue(all(len(x)==1 for x in files.values()))
if __name__=="__main__":unittest.main()
