"""Offline tests: synthetic fixtures are not real NBA records."""
import copy
from datetime import datetime, timezone
import json
import unittest
from v8_nba_source_reconciliation import reconcile, grade_leg, grade_ticket, SCOREBOARD, source_age

NOW=datetime(2026,12,12,23,0,tzinfo=timezone.utc)
def fixture(status=3):
    espn={"espn_event_id":"1","matchup":"Boston Celtics @ New York Knicks",
          "home_team":"New York Knicks","away_team":"Boston Celtics",
          "scheduled_start_et":"2026-12-12T17:00:00-05:00",
          "source_event_state":"post" if status==3 else "in",
          "score_away":105,"score_home":101,"period":4}
    game={"gameId":"0000000001","gameTimeUTC":"2026-12-12T22:00:00Z",
          "gameStatus":status,"period":4,"gameClock":"PT01M00.00S",
          "awayTeam":{"teamCity":"Boston","teamName":"Celtics","score":105,"players":[]},
          "homeTeam":{"teamCity":"New York","teamName":"Knicks","score":101,
                      "players":[{"personId":12,"name":"Synthetic Player","played":"1",
                                  "statistics":{"points":20,"reboundsTotal":5,"assists":3,"threePointersMade":4}}]}}
    board={"meta":{"time":NOW.isoformat()},"scoreboard":{"gameDate":"2026-12-12","games":[game]}}
    box={"meta":{"time":NOW.isoformat()},"game":copy.deepcopy(game)}
    return {"games":[espn]},board,box

def run(espn,board,box):
    return reconcile(espn,fetcher=lambda url:json.dumps(board if url==SCOREBOARD else box).encode(),clock=lambda:NOW)["games"][0]

class ReconciliationTest(unittest.TestCase):
    def test_final_and_exact_grades(self):
        row=run(*fixture())
        self.assertEqual(row["status"],"MATCHED_PUBLIC_FINAL")
        for leg,wanted in [
            ({"market":"moneyline","side":"away"},"PUBLIC_WIN"),
            ({"market":"spread","side":"home","line":5.5},"PUBLIC_WIN"),
            ({"market":"spread","side":"home","line":4},"PUBLIC_PUSH"),
            ({"market":"total","side":"over","line":206.5},"PUBLIC_LOSS"),
            ({"market":"pr","side":"at_least","line":25,"player_id":"12"},"PUBLIC_WIN"),
            ({"market":"points","side":"over","line":20.5,"player_id":"12"},"PUBLIC_LOSS"),
            ({"market":"threes","side":"over","line":3.5,"player_id":"12"},"PUBLIC_WIN"),
            ({"market":"points","side":"at_least","line":20,"player_id":"13"},"UNVERIFIED")]:
            self.assertEqual(grade_leg(dict(leg,espn_event_id="1"),row),wanted)
        self.assertFalse(row["sportsbook_settlement_verified"])
    def test_mismatched_event(self):
        e,b,x=fixture()
        b["scoreboard"]["games"][0]["homeTeam"]["teamName"]="Other"
        self.assertEqual(run(e,b,x)["status"],"UNMATCHED_OR_AMBIGUOUS_GAME")
    def test_score_conflict(self):
        e,b,x=fixture()
        e["games"][0]["score_home"]=100
        self.assertEqual(run(e,b,x)["status"],"SOURCE_SCORE_DISAGREEMENT")
    def test_box_conflict(self):
        e,b,x=fixture()
        x["game"]["homeTeam"]["score"]=100
        row=run(e,b,x)
        self.assertEqual(row["status"],"MATCHED_PUBLIC_FINAL")
        self.assertEqual(row["player_stats"],{})
    def test_stale_live(self):
        e,b,x=fixture(2)
        x["meta"]["time"]="2026-12-12T22:50:00Z"
        row=run(e,b,x)
        self.assertIsNone(row["live_score"])
        self.assertEqual(row["player_stats"],{})
    def test_fresh_live_not_settlement(self):
        row=run(*fixture(2))
        self.assertEqual(row["status"],"MATCHED_RECENT_PUBLIC_SNAPSHOT")
        self.assertEqual(grade_leg({"espn_event_id":"1","market":"moneyline","side":"away"},row),"UNVERIFIED")
    def test_no_assumed_timezone(self):
        self.assertIsNone(source_age({"meta":{"time":"2026-12-12T23:00:00"}},NOW))
    def test_missing_box_keeps_public_final(self):
        e,b,x=fixture()
        self.assertEqual(run(e,b,{})["status"],"MATCHED_PUBLIC_FINAL")

    def test_http_failure_visible_without_secrets(self):
        from urllib.error import HTTPError
        def blocked(url):
            raise HTTPError(url,403,"private detail",None,None)
        result=reconcile({"games":[]},fetcher=blocked,clock=lambda:NOW)
        self.assertEqual(result["failure_reason"],"HTTP_403")
        self.assertEqual(result["failure_stage"],"SCOREBOARD_FETCH")
        self.assertNotIn("private detail",str(result))
    def test_wrong_board_date_visible(self):
        e,b,x=fixture()
        b["scoreboard"]["gameDate"]="2026-12-11"
        result=reconcile(e,fetcher=lambda _:json.dumps(b).encode(),clock=lambda:NOW)
        self.assertEqual(result["failure_reason"],"SOURCE_DATE_MISMATCH")
    def test_ticket_scope_and_missing_event(self):
        row=run(*fixture())
        leg={"espn_event_id":"1","market":"moneyline","side":"away",
             "settlement_scope":"full_game_including_overtime"}
        result=grade_ticket([leg,dict(leg,espn_event_id="2"),dict(leg,settlement_scope="first_half")],{"games":[row]})
        self.assertEqual(result["leg_outcomes"],["PUBLIC_WIN","UNVERIFIED","UNVERIFIED"])
        self.assertIsNone(result["ticket_payout"])
        self.assertFalse(result["sportsbook_settlement_verified"])
    def test_duplicate_event_withheld(self):
        row=run(*fixture())
        leg={"espn_event_id":"1","market":"moneyline","side":"away","settlement_scope":"full_game_including_overtime"}
        self.assertEqual(grade_ticket([leg],{"games":[row,row]})["leg_outcomes"],["UNVERIFIED"])

if __name__=="__main__":
    unittest.main()
