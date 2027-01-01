"""Regression for real Dec 31 transfer facts with synthetic source payloads."""
import unittest
from datetime import datetime, timezone, timedelta
from copy import deepcopy

from nba_transaction_guard import (
    CONFIRMED_MOVES, known_move_conflict, check_transaction_review, unresolved_departure_reason,
)
from roster_validation import check_player_roster
from availability_validation import check_availability
from challenger_nba_pregame_roster_identity import review_identity
from challenger_nba_active_list_conflict_gate import _make_blocked_row
from challenger_audit import validate
from test_challenger_audit import observation, EVENTS

NOW = datetime(2027, 1, 1, 11, 0, tzinfo=timezone.utc)
TRADE = datetime(2026, 12, 31, 23, 2, tzinfo=timezone.utc)

def manifest(team="Golden State Warriors"):
    return {
        "league":"nba","provider_player_id":"dk-fixture",
        "official_player_id":"203076","player_name":"Anthony Davis",
        "team":team,"status":"active","source_url":"https://www.nba.com/player/203076",
        "verified_at_utc":"2027-01-01T10:30:00Z",
        "transaction_review":{
            "status":"reviewed_no_unresolved_transactions",
            "source_scope":"league_and_team_transactions",
            "official_player_id":"203076","current_team":team,
            "league_transaction_source_url":"https://www.nba.com/players/transactions",
            "team_transaction_source_url":"https://www.nba.com/warriors/news/example-fixture",
            "current_roster_source_url":"https://www.nba.com/player/203076",
            "league_transaction_sha256":"a"*64,
            "team_transaction_sha256":"b"*64,
            "current_roster_sha256":"c"*64,
            "league_transaction_observed_at_utc":"2027-01-01T10:20:00Z",
            "team_transaction_observed_at_utc":"2027-01-01T10:20:00Z",
            "current_roster_observed_at_utc":"2027-01-01T10:20:00Z",
            "reviewed_at_utc":"2027-01-01T10:35:00Z",
        },
    }

def quote(team="Golden State Warriors"):
    return {"league":"nba","player_id":"dk-fixture","player_name":"Anthony Davis",
            "home_team":team,"away_team":"San Antonio Spurs","recorded_at":NOW.isoformat()}

def review_row(name="Anthony Davis", reason="Not With Team", observation_time=NOW):
    row={"game_date_et":"2027-01-01","matchup":"SAS@WAS","team_name":"Washington Wizards",
         "source_player_name_display":name,"source_injury_designation":"Out","source_reason":reason}
    key=("2027-01-01","SAS@WAS")
    candidates={key:{"game_id":"0022600486","espn_id":"401910235",
                     "home":"Washington Wizards","away":"San Antonio Spurs"}}
    player={"person_id":"203076","team_id":"1610612764","printed_player_name":name,
            "raw_game_roster_status":"ACTIVE","raw_not_playing_reason":None}
    boxes={key:{"home":{name.casefold():player},"away":{}}}
    return review_identity([row],candidates,{},boxes,{},observation_time,reviewed_at=NOW)[0][0]

class TransactionGuardTests(unittest.TestCase):
    def test_verified_moves_all_four_players_block_old_team(self):
        for pid,name,old,new,_,sources in CONFIRMED_MOVES:
            with self.subTest(name=name):
                r=known_move_conflict(name,old,pid,NOW)
                self.assertEqual(r["status"],"confirmed_transaction_roster_team_conflict_hold")
                self.assertEqual(r["expected_team_candidate"],new)
                self.assertEqual(len(sources),2)
                self.assertIsNone(known_move_conflict(name,new,pid,NOW))

    def test_no_future_transaction_leakage(self):
        self.assertIsNone(known_move_conflict("Anthony Davis","WAS","203076",TRADE-timedelta(seconds=1)))

    def test_name_only_is_hold_not_id_assignment(self):
        r=review_row("Davis, Anthony")
        self.assertTrue(r["transaction_conflict_hold"])
        self.assertIsNone(r["nba_person_id_candidate"])
        self.assertFalse(r["bet_ready"])
        self.assertEqual(r["crosscheck_status"],"confirmed_transaction_roster_team_conflict_hold")

    def test_fresh_but_stale_club_and_available_roster_are_blocked(self):
        r=manifest("Washington Wizards")
        reasons=check_player_roster(quote("Washington Wizards"),{("nba","dk-fixture"):r})
        self.assertIn("confirmed_transaction_roster_team_conflict_hold",reasons)
        self.assertNotIn("roster_stale_or_future",reasons)

    def test_old_pdf_observed_before_trade_but_reviewed_after_trade(self):
        r=review_row(reason="Injury",observation_time=TRADE-timedelta(seconds=1))
        self.assertTrue(r["transaction_conflict_hold"])
        self.assertIsNone(r["nba_person_id_candidate"])

    def test_generic_departure_requires_hold_even_when_not_in_known_trade_list(self):
        r=review_row("Example Player","Not With Team")
        self.assertTrue(r["transaction_conflict_hold"])
        self.assertEqual(r["crosscheck_status"],"unresolved_nba_departure_or_transaction_hold")
        self.assertIsNone(r["nba_person_id_candidate"])
        self.assertTrue(unresolved_departure_reason("Trade pending"))
        self.assertFalse(unresolved_departure_reason("Right knee strain"))

    def test_new_team_still_requires_current_transaction_sources(self):
        r=manifest()
        del r["transaction_review"]
        self.assertIn("nba_current_transaction_review_missing",check_transaction_review(quote(),r))

    def test_synthetic_complete_manifest_only_passes_this_guard(self):
        self.assertEqual(check_transaction_review(quote(),manifest()),[])

    def test_future_stale_and_pretrade_sources_block(self):
        for value in ("2026-12-31T22:30:00Z","2027-01-01T08:59:59Z","2027-01-01T11:01:00Z"):
            r=manifest()
            r["transaction_review"]["team_transaction_observed_at_utc"]=value
            self.assertTrue(check_transaction_review(quote(),r))

    def test_bad_id_team_and_source_receipt_block(self):
        r=manifest()
        r["transaction_review"].update({"official_player_id":"123","current_team":"Washington Wizards",
                                       "league_transaction_source_url":"https://fake.example",
                                       "league_transaction_sha256":"a"})
        reasons=check_transaction_review(quote(),r)
        for key in ("nba_transaction_identity_or_status_unresolved",
                    "nba_transaction_independent_sources_missing","nba_transaction_source_receipt_missing"):
            self.assertIn(key,reasons)

    def test_available_status_cannot_override_reported_departure(self):
        row=quote()
        row["event_id"]="test"
        status={"player_name":"Anthony Davis","team":"Golden State Warriors",
                "injury_status":"available","lineup_status":"confirmed_active",
                "verified_at_utc":"2027-01-01T10:35:00Z",
                "source_url":"https://www.nba.com","source_reason":"Trade pending"}
        self.assertIn("unresolved_nba_departure_or_transaction_hold",
                     check_availability(row,{("nba","dk-fixture","test"):status}))

    def test_reconciliation_propagates_hold(self):
        r=review_row()
        out=_make_blocked_row(r,"no_verified_scheduled_roster_source")
        self.assertEqual(out["reconciliation_status"],"nba_transaction_conflict_unresolved_hold")
        self.assertTrue(out["transaction_conflict_hold"])
        self.assertIsNone(out["nba_person_id_candidate"])
        self.assertFalse(out["bet_ready"])

    def test_nba_quote_audit_quarantines_stale_team_despite_fresh_status(self):
        r=manifest("Washington Wizards")
        row=observation(market_type="player_points",is_player_prop=True,selection="Over",
                        selection_type="over",player_id="dk-fixture",player_name="Anthony Davis",
                        home_team="Washington Wizards",away_team="San Antonio Spurs",line=24.5,
                        timestamp="2027-01-01T10:59:00Z",recorded_at=NOW.isoformat(),
                        event_start_time="2027-01-01T22:00:00Z")
        ev={"fixture-001":dict(EVENTS["fixture-001"],home_team=row["home_team"],
                              away_team=row["away_team"],start_utc=row["event_start_time"])}
        avail={("nba","dk-fixture","fixture-001"):{"player_name":"Anthony Davis",
             "provider_player_id":"dk-fixture","team":"Washington Wizards","league":"nba",
             "injury_status":"available","lineup_status":"confirmed_active",
             "checked_at":"2027-01-01T10:40:00Z","verified_at_utc":"2027-01-01T10:40:00Z",
             "source_url":"https://www.nba.com/wizards/roster","event_id":"fixture-001"}}
        self.assertIn("confirmed_transaction_roster_team_conflict_hold",
                      validate(row,ev,{("nba","dk-fixture"):r},avail))

if __name__=="__main__":
    unittest.main()
