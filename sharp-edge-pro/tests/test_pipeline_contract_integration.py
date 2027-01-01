"""End-to-end offline regression: real collector normalizer, both adapters, timeline."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/"sharp-edge-pro"))
from collector import normalize_quote
from archive_contract import SPORTS, validate
from import_collector_snapshots import convert
from split_existing_sharpapi import split

def fixture(league, **changes):
    raw={"league":league,"sportsbook":"draftkings","is_live":False,
         "event_start_time":"2027-01-01T20:30:00Z","timestamp":"2027-01-01T19:59:30Z",
         "event_id":league+"-fixture","market_type":"moneyline","selection":"home",
         "odds_american":-110,"odds_decimal":1.909,"home_team":"Home","away_team":"Away"}
    raw.update(changes)
    return normalize_quote(raw,datetime(2027,1,1,20,0,tzinfo=timezone.utc))

class ContractIntegrationTests(unittest.TestCase):
    def test_eight_league_collector_outputs_reach_matching_timeline_only(self):
        rows=[fixture(s) for s in SPORTS]
        self.assertTrue(all(r is not None and r["is_live"] is False for r in rows))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);src=p/"sharpapi_dk_fixture.jsonl"
            src.write_text("".join(json.dumps(r)+"\n" for r in rows))
            initial=src.read_bytes()
            a=convert(src,p/"imported");b=split(src,p/"split")
            self.assertEqual(a["accepted"],8);self.assertEqual(b["sport_rows"],{s:1 for s in SPORTS})
            self.assertEqual(src.read_bytes(),initial)
            for s in SPORTS:
                self.assertEqual((p/"imported"/f"{s}_fixture.jsonl").read_bytes(),(p/"split"/f"{s}_fixture.jsonl").read_bytes())
                out=p/f"{s}.json"
                r=subprocess.run([sys.executable,str(ROOT/"sharp-edge-pro/run_sport.py"),"--sport",s,"--input",str(p/"split"/f"{s}_fixture.jsonl"),"--output",str(out)],capture_output=True,text=True)
                self.assertEqual(r.returncode,0,r.stderr)
                v=json.loads(out.read_text()); self.assertEqual(len(v["markets"]),1)
                self.assertEqual(v["markets"][0]["event_id"],s+"-fixture")
                self.assertEqual(v["certified_takes"],0)
                self.assertEqual(v["status"],"HOLD")
    def test_legacy_archive_missing_live_flag_remains_hold(self):
        row=fixture("nba");row.pop("is_live")
        with self.assertRaises(ValueError):validate(row)
    def test_foreign_book_and_invalid_timestamp_and_missing_source_remain_hold(self):
        for change in [{"sportsbook":"unknown"},{"recorded_at":"2027-01-01T20:31:00Z"},{"recorded_at":"2027-01-01T20:29:00Z"},{"source":None},{"is_live":True},{"odds_american":float("nan")},{"model_probability":.9}]:
            with self.subTest(change=change),self.assertRaises(ValueError):validate(dict(fixture("nba"),**change))
    def test_non_live_flag_preserved_only_when_explicit(self):
        self.assertIsNone(fixture("nba",is_live=None))
        self.assertIsNone(fixture("nba",is_live=True))
        self.assertIs(fixture("nba")["is_live"],False)
    def test_existing_output_replaced_with_hold_when_processor_fails(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/"snapshots").mkdir();(p/"sharp-edge-pro/output").mkdir(parents=True)
            (p/"sharp-edge-pro/generate_all_sports.py").write_text((ROOT/"sharp-edge-pro/generate_all_sports.py").read_text())
            (p/"sharp-edge-pro/run_sport.py").write_text("raise SystemExit(1)\n")
            (p/"snapshots/nba_fixture.jsonl").write_text(json.dumps(fixture("nba"))+"\n")
            out=p/"sharp-edge-pro/output/nba_timeline.json"
            out.write_text(json.dumps({"sport":"nba","status":"HOLD","certified_takes":0,"markets":[{"event_id":"old"}]}))
            r=subprocess.run([sys.executable,"sharp-edge-pro/generate_all_sports.py"],cwd=p,capture_output=True)
            self.assertNotEqual(r.returncode,0); self.assertEqual(json.loads(out.read_text())["markets"],[])
if __name__=="__main__":unittest.main()
