"""Validate that research-only odds rows fail closed on provenance and time."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
class PregameValidatorTests(unittest.TestCase):
    def run_row(self, overrides):
        row={"league":"nba","record_type":"pregame_odds_observation",
             "event_id":"game1","sportsbook":"draftkings","source":"sharpapi_rest","certified_prediction":False,"model_probability":None,"is_live":False,"market_type":"moneyline","selection":"home","recorded_at":"2026-12-25T19:31:00Z",
             "event_start_time":"2026-12-25T20:00:00Z",
             "timestamp":"2026-12-25T19:30:00Z",
             "odds_american":-110}
        row.update(overrides)
        with tempfile.TemporaryDirectory() as temp:
            src=Path(temp)/"nba.jsonl";out=Path(temp)/"out.json"
            src.write_text(json.dumps(row)+"\n")
            proc=subprocess.run([sys.executable,str(ROOT/"run_sport.py"),
                  "--sport","nba","--input",str(src),"--output",str(out)],
                  cwd=ROOT,capture_output=True,text=True)
            self.assertEqual(proc.returncode,0,proc.stderr)
            return json.loads(out.read_text())
    def test_valid_pregame_dk_row_retained_as_hold(self):
        r=self.run_row({})
        self.assertEqual(len(r["markets"]),1)
        self.assertEqual(r["certified_takes"],0)
        self.assertEqual(r["markets"][0]["status"],"HOLD")
    def test_other_sportsbook_rejected(self):
        self.assertEqual(len(self.run_row({"sportsbook":"Unknown"})["markets"]),0)
    def test_after_start_rejected(self):
        self.assertEqual(len(self.run_row({"timestamp":"2026-12-25T20:01:00Z"})["markets"]),0)
    def test_equal_start_rejected(self):
        self.assertEqual(len(self.run_row({"timestamp":"2026-12-25T20:00:00Z"})["markets"]),0)
    def test_naive_timestamp_rejected(self):
        self.assertEqual(len(self.run_row({"timestamp":"2026-12-25T19:30:00"})["markets"]),0)
    def test_stale_relative_to_event_rejected(self):
        self.assertEqual(len(self.run_row({"timestamp":"2026-12-10T19:30:00Z"})["markets"]),0)
    def test_missing_price_rejected(self):
        self.assertEqual(len(self.run_row({"odds_american":None})["markets"]),0)
    def test_missing_event_id_rejected(self):
        self.assertEqual(len(self.run_row({"event_id":None})["markets"]),0)
if __name__=="__main__":unittest.main()
