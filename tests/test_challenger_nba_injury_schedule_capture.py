import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from challenger_nba_injury_schedule_capture import capture

NOW = datetime(2026, 12, 30, 20, tzinfo=timezone.utc)


def game(i, state="pre", date="2026-12-31T00:00Z"):
    return {"id": str(i), "date": date, "status": {"type": {"state": state}},
            "competitions": [{"competitors": [
                {"homeAway": "home", "team": {"displayName": "Detroit Pistons"}},
                {"homeAway": "away", "team": {"displayName": "New Orleans Pelicans"}}]}]}


class Tests(unittest.TestCase):
    def run_capture(self, games, mismatch=False):
        data = {"events": games}
        raw = json.dumps(data if not mismatch else {"events": []}).encode()
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "capture"
            report = capture(p, fetch=lambda url: (data, raw), now=lambda: NOW)
            rows = [json.loads(x) for x in (p / "events.jsonl").read_text().splitlines()]
            return report, rows

    def test_only_future_scheduled_today_and_research_only(self):
        r, rows = self.run_capture([game(1), game(2, "post"),
            game(3, date="2026-12-30T19:00Z"),game(4,date="2026-12-31T23:00Z")])
        self.assertEqual([x["espn_schedule_event_id"] for x in rows], ["1"])
        self.assertEqual(r["future_events"],1)
        self.assertFalse(rows[0]["bet_ready"])
        self.assertIsNone(rows[0]["model_probability"])
        self.assertFalse(rows[0]["champion_001_modified"])

    def test_duplicate_identity_holds(self):
        r, rows=self.run_capture([game(1),game(1)])
        self.assertEqual(rows,[])
        self.assertEqual(r["status"],"HOLD_schedule_source_unavailable")

    def test_mismatch_holds(self):
        r, rows=self.run_capture([game(1)], mismatch=True)
        self.assertEqual(rows,[])
        self.assertEqual(r["certified_picks"],0)

if __name__=="__main__":
    unittest.main()
