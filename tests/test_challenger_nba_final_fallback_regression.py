"""Deterministic fallback regression tests; no external NBA calls or model activation."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from challenger_nba_official_final_crosscheck import (
    date_scoped_official_finals, main,
)
from test_challenger_nba_official_final_crosscheck import case, official


def daily():
    game = dict(official()["leagueSchedule"]["gameDates"][0]["games"][0])
    game["gameTimeUTC"] = game.pop("gameDateTimeUTC")
    return {"scoreboard": {"games": [game]}}


class NbaFinalFallbackTests(unittest.TestCase):
    def test_primary_failure_fallback_agrees_without_training(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            src = root / "candidates.jsonl"
            src.write_text(json.dumps(case()) + "\n", encoding="utf-8")
            def fetch(url):
                if "scheduleLeagueV2" in url:
                    raise OSError("primary unavailable")
                return daily()
            with patch("challenger_nba_official_final_crosscheck.fetch_official_schedule", side_effect=fetch):
                self.assertEqual(main(["--candidates", str(src), "--output-dir", str(root)]), 0)
            report = json.loads((root / "nba_official_final_crosscheck_report.json").read_text())
            self.assertEqual(report["second_source_published_final_score_agreements"], 1)
            self.assertEqual(report["independently_qualified_training_records"], 0)
            self.assertEqual(report["bet_ready_selections"], 0)
            self.assertFalse((root / "historical_results.jsonl").exists())

    def test_both_sources_unavailable_stay_quarantined(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            src = root / "candidates.jsonl"
            src.write_text(json.dumps(case()) + "\n", encoding="utf-8")
            with patch("challenger_nba_official_final_crosscheck.fetch_official_schedule",
                       side_effect=OSError("denied")):
                self.assertEqual(main(["--candidates", str(src), "--output-dir", str(root)]), 0)
            report = json.loads((root / "nba_official_final_crosscheck_report.json").read_text())
            self.assertEqual(report["second_source_published_final_score_agreements"], 0)
            self.assertEqual(report["by_status"]["nba_official_source_unavailable"], 1)
            self.assertEqual(report["independently_qualified_training_records"], 0)

    def test_date_fallback_is_bounded_and_reports_unchecked(self):
        records = [case(event_id=str(401701001 + i),
                        start_utc=f"2026-10-{20+i:02d}T23:00:00+00:00")
                   for i in range(6)]
        with patch("challenger_nba_official_final_crosscheck.fetch_official_schedule",
                   return_value=daily()) as fetch:
            _, report = date_scoped_official_finals(records, max_dates=4)
        self.assertEqual(fetch.call_count, 4)
        self.assertEqual(report["dates_not_checked"], 2)


if __name__ == "__main__":
    unittest.main()
