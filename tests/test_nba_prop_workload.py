"""Synthetic pregame cases. No sportsbook receipts or real model scores."""
import unittest
from datetime import datetime, timedelta, timezone

from challenger_ticket_preflight import audit_slip
from research.nba_all_markets_best_bet import MARKETS, evaluate
from v8_nba_player_recent_form import SOURCE_PREFIX, build_player_form


NOW = datetime(2026, 11, 13, 21, tzinfo=timezone.utc)
TIP = (NOW + timedelta(hours=2)).isoformat()
FLAGS = dict(champion_verified=True, draftkings_verified=True,
             odds_integrity_verified=True, calibration_verified=True)


def fixture():
    readiness = dict(event_id="g", person_id="p", availability="confirmed_active",
                     source_sha256="a"*64, availability_checked_at_utc=NOW.isoformat(),
                     minutes_projected_at_utc=NOW.isoformat(),
                     minutes_restriction="none_confirmed", rotation_reviewed=True,
                     foul_risk_reviewed=True, minutes_low=24, minutes_mean=30, minutes_high=35)
    return dict(market="player_pr_over", line=18.5, selection="Example center",
                event_id="g", person_id="p", espn_event_id="9000", espn_player_id="101",
                espn_team_id="20", start_utc=TIP, snapshot_utc=NOW.isoformat(),
                features={"minutes": 30}, player_readiness_evidence=readiness,
                champion_probability=.55, decimal_odds=2.0,
                receipts=dict.fromkeys(("model", "odds", "timestamp", "roster", "injury"), "fixture"))


def history():
    return [dict(sport="nba", event_id=str(i), player_id="101", team_id="20",
                 source_url=SOURCE_PREFIX + str(i), minutes=30, did_not_play=False,
                 raw_stat_labels=["MIN", "PF"], raw_stat_values=["30", "2"],
                 event_start_utc=(NOW-timedelta(days=9-i)).isoformat(),
                 fetched_at_utc=NOW.isoformat(), independently_verified_player_stats=False,
                 historical_prop_settlement_verified=False, qualified_for_player_prop_training=False,
                 champion_001_modified=False) for i in range(1, 6)]


def forms(boxes):
    target = dict(espn_event_id="9000", player_id="101", start_utc=TIP)
    player = build_player_form(boxes, [target], NOW.isoformat())["players"]["9000:101"]
    return {("g", "p"): player}


def board(row, evidence=None, **flags):
    return evaluate([row], verified_player_forms=evidence, now=NOW, **{**FLAGS, **flags})


class WorkloadTests(unittest.TestCase):
    def test_original_receipt_fields_alone_can_no_longer_promote_any_prop(self):
        for market in MARKETS:
            if market.startswith("player_"):
                row = dict(fixture(), market=market, workload_evidence_verified=True)
                del row["player_readiness_evidence"]
                result = board(row)
                self.assertIsNone(result["best_bet"], market)
                self.assertEqual(result["hold_count"], 1)
                self.assertIsNone(result["markets"][0]["expected_value"])

    def test_stable_history_still_needs_independent_checks(self):
        row, evidence = fixture(), forms(history())
        for market in ("player_pr_over", "player_pra_over", "player_assists_under"):
            self.assertEqual(board(dict(row, market=market), evidence)["take_count"], 1)
        self.assertEqual(board(row, evidence, champion_verified="false")["hold_count"], 1)
        self.assertEqual(board(dict(row, verified_player_forms=evidence))["hold_count"], 1)
        row["player_readiness_evidence"]["foul_risk_reviewed"] = "true"
        self.assertEqual(board(row, evidence)["hold_count"], 1)

    def test_short_high_foul_appearance_blocks_board_and_parlay_ev(self):
        boxes = history()
        boxes[-1].update(minutes=16.467, raw_stat_values=["16:28", "5"])
        evidence = forms(boxes)
        row = fixture()
        code = "nba_high_foul_game_below_reviewed_low"
        self.assertEqual(board(row, evidence)["markets"][0]["reason"], code)
        leg = dict(row, league="NBA", market_type="player_combo", is_player_prop=True,
                   player_name="Example center", odds_american=100, availability_verified=True,
                   dk_quote_verified=True, model_probability=.55, model_probability_verified=True,
                   workload_evidence_verified=True, game_script_review_verified=True,
                   exact_stat_line_calibration_verified=True)
        result = audit_slip([leg], 100, .55, True, True, verified_player_forms=evidence, now=NOW)
        self.assertEqual(result["decision"], "PASS")
        self.assertIn(code, result["blockers"])
        self.assertIsNone(result["legs"][0]["model_ev_per_unit_if_verified"])
        self.assertIsNone(result["combined_model_ev_per_unit_if_verified"])
        self.assertFalse(result["champion_001_modified"])

    def test_two_below_floor_and_boundary(self):
        boxes = history()
        for box in boxes[:2]:
            box.update(minutes=23, raw_stat_values=["23", "3"])
        self.assertEqual(board(fixture(), forms(boxes))["markets"][0]["reason"],
                         "nba_repeated_minutes_below_reviewed_low")
        boxes[0].update(minutes=24, raw_stat_values=["24", "5"])
        self.assertEqual(board(fixture(), forms(boxes))["take_count"], 1)

    def test_bad_pf_incomplete_wrong_team_and_immature_data_are_held(self):
        for change in (dict(raw_stat_values=["30", ""]), dict(raw_stat_values=["30", "7"]),
                       dict(raw_stat_labels=["PF", "PF"]), dict(raw_stat_labels=["MIN", "PTS"]),
                       dict(team_id="other"), dict(did_not_play=True),
                       dict(event_start_utc=(NOW-timedelta(hours=47)).isoformat())):
            boxes = history()
            boxes[-1].update(change)
            self.assertEqual(board(fixture(), forms(boxes))["hold_count"], 1, change)

    def test_wrong_player_or_event_stale_or_future_data_never_rank(self):
        for change in (dict(historical_espn_player_id="999"), dict(scheduled_event_id="999"),
                       dict(forecast_as_of_utc=(NOW+timedelta(seconds=1)).isoformat()),
                       dict(forecast_as_of_utc=(NOW-timedelta(hours=25)).isoformat()),
                       dict(scheduled_start_utc=NOW.isoformat())):
            evidence = forms(history())
            evidence["g", "p"].update(change)
            self.assertEqual(board(fixture(), evidence)["hold_count"], 1, change)
        row = fixture()
        row["player_readiness_evidence"]["minutes_projected_at_utc"] = TIP
        self.assertEqual(board(row, forms(history()))["hold_count"], 1)
