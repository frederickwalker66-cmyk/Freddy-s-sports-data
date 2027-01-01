"""Regression tests for #394, using temporary snapshots and a stub processor."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "generate_all_sports.py"
SPORTS = ("nba","nfl","nhl","mlb","ncaaf","ncaab","mls","uefa_champions_league")

class TimelineGateTests(unittest.TestCase):
    def run_case(self, files):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"snapshots").mkdir()
            (root/"sharp-edge-pro").mkdir()
            (root/"sharp-edge-pro"/"generate_all_sports.py").write_text(SCRIPT.read_text())
            (root/"sharp-edge-pro"/"run_sport.py").write_text(
                "import argparse,json\nfrom pathlib import Path\np=argparse.ArgumentParser()\np.add_argument('--sport');p.add_argument('--input');a=p.parse_args()\nrows=[json.loads(s) for s in Path(a.input).read_text().splitlines() if s.strip()]\nrows=[r for r in rows if r.get('league')==a.sport and r.get('record_type')=='pregame_odds_observation']\nout=Path('sharp-edge-pro/output')/f'{a.sport}_timeline.json'\nout.write_text(json.dumps(dict(sport=a.sport,status='HOLD',certified_takes=0,markets=rows)))\n"
            )
            for name, data in files.items():
                (root/"snapshots"/name).write_text(data)
            proc = subprocess.run([sys.executable,"sharp-edge-pro/generate_all_sports.py"],cwd=root,capture_output=True,text=True)
            reports = {p.stem.replace("_timeline",""):json.loads(p.read_text())
                       for p in (root/"sharp-edge-pro"/"output").glob("*.json")}
            return proc, reports

    def test_no_snapshots_fails_with_eight_holds(self):
        result,reports=self.run_case({})
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(len(reports),8)
        self.assertTrue(all(x["certified_takes"]==0 for x in reports.values()))

    def test_only_nba_never_routes_to_other_sports(self):
        row=json.dumps(dict(league="nba",record_type="pregame_odds_observation",event_id="a"))
        result,reports=self.run_case({"nba_20261224.jsonl":row})
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(len(reports["nba"]["markets"]),1)
        self.assertEqual(len(reports["nfl"]["markets"]),0)

    def test_all_sports_with_valid_rows_pass_research_gate_only(self):
        files={f"{sport}_20261224.jsonl":json.dumps(dict(league=sport,record_type="pregame_odds_observation",event_id=sport)) for sport in SPORTS}
        result,reports=self.run_case(files)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue(all(x["status"]=="HOLD" and x["certified_takes"]==0 for x in reports.values()))

    def test_older_snapshot_downloaded_later_never_masks_newer_capture(self):
        newer=json.dumps(dict(league="nba",record_type="pregame_odds_observation",event_id="newer"))
        older=json.dumps(dict(league="nba",record_type="pregame_odds_observation",event_id="older"))
        result,reports=self.run_case({"nba_20270101T090000Z.jsonl":newer,"nba_20270101T080000Z.jsonl":older})
        self.assertEqual(reports["nba"]["markets"][0]["event_id"],"newer")

    def test_wrong_league_contents_fail(self):
        files={f"{sport}_20261224.jsonl":json.dumps(dict(league="nba",record_type="pregame_odds_observation")) for sport in SPORTS}
        result,_=self.run_case(files)
        self.assertNotEqual(result.returncode,0)

    def test_corrupt_json_fails(self):
        files={f"{sport}_20261224.jsonl":"{bad-json" for sport in SPORTS}
        result,_=self.run_case(files)
        self.assertNotEqual(result.returncode,0)

if __name__=="__main__":
    unittest.main()
