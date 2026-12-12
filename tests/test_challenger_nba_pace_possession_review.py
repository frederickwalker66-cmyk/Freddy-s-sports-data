"""Synthetic pace and possession fixtures; not evidence of predictive accuracy."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import unittest

from challenger_nba_matchup_context import pace_possession_review

START = datetime(2026,12,12,0,tzinfo=timezone.utc)
SNAP = START-timedelta(minutes=10)


def fixture():
    row = dict(event_id="target",team_id="home",opponent_team_id="away",
               contract="total_over",snapshot_utc=SNAP.isoformat(),start_utc=START.isoformat())
    block={k:row[k] for k in ("event_id","team_id","opponent_team_id","contract")}
    block.update(source_sha256="a"*64,as_of_utc=SNAP.isoformat(),
                 window_start_utc=(START-timedelta(days=14)).isoformat(),
                 window_end_utc=(START-timedelta(days=1)).isoformat(),
                 possession_basis="reviewed_actual_team_possessions",
                 complete_game_coverage_reviewed=True)
    for side, team in (("team","home"),("opponent","away")):
        games=[]
        for i in range(5):
            tip=START-timedelta(days=2+i)
            games.append(dict(event_id=team+str(i),team_id=team,status="final",
                              start_utc=tip.isoformat(),
                              final_observed_utc=(tip+timedelta(hours=3)).isoformat(),
                              duration_minutes=48,offensive_possessions=100,
                              defensive_possessions=100,points_for=115,points_against=105))
        block[side]=dict(team_id=team,source_sha256="b"*64,as_of_utc=SNAP.isoformat(),games=games)
    row["pace_possession_evidence"]=block
    return row


class PaceReviewTests(unittest.TestCase):
    def review(self,row):
        return pace_possession_review(row,market="total",context_features={"ctx_rest_advantage_days":0})

    def test_reference_not_probability(self):
        result=self.review(fixture())
        self.assertEqual(result["status"],"REVIEW_ATTESTED_PACE_DIAGNOSTIC_ONLY")
        self.assertAlmostEqual(result["regulation_possessions_reference"],100)
        self.assertAlmostEqual(result["regulation_total_points_reference"],220)
        self.assertIsNone(result["future_blowout_probability"])
        self.assertFalse(result["probability_replaced"])

    def test_overtime_normalization(self):
        row=fixture()
        for side in ("team","opponent"):
            for game in row["pace_possession_evidence"][side]["games"]:
                game.update(duration_minutes=53,offensive_possessions=110,defensive_possessions=110)
        self.assertAlmostEqual(self.review(row)["regulation_possessions_reference"],48*110/53)

    def test_quarantine_mismatched_or_future_data(self):
        for field,value in (("event_id","target"),("duration_minutes",49),
                ("offensive_possessions",80),("final_observed_utc",START.isoformat()),
                ("points_for",105),("status","scheduled"),("LastPlay","Scrambled")):
            row=fixture()
            row["pace_possession_evidence"]["team"]["games"][0][field]=value
            with self.subTest(field=field):
                self.assertEqual(self.review(row)["status"],"HOLD")
        row=fixture()
        row["pace_possession_evidence"]["complete_game_coverage_reviewed"]=False
        self.assertEqual(self.review(row)["status"],"HOLD")

    def test_small_sample_and_missing_context(self):
        row=fixture()
        self.assertEqual(pace_possession_review(row,market="total",context_features={})["status"],"HOLD")
        row["pace_possession_evidence"]["team"]["games"].pop()
        self.assertEqual(self.review(row)["status"],"HOLD")


if __name__=="__main__":
    unittest.main()
