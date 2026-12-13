from datetime import datetime, timezone
import unittest

from challenger_oos_calibration import score
from challenger_reverse_edge import reverse_edge


def row(i, **overrides):
    value = dict(league="nba", market_type="moneyline", model_version="fixture",
                 event_id=str(i), settlement="LOSS", model_probability=.65,
                 independent_outcome_verified=True, historical_pregame_features_verified=True,
                 model_output_before_event_verified=True, chronological_holdout=True,
                 model_training_excludes_holdout=True, champion_001_modified=False,
                 decision_sportsbook="DraftKings", decision_market_two_sided_verified=True,
                 same_book_decision_lines_verified=True,
                 decision_exact_contract_verified=True, decision_quotes_available_at_forecast_verified=True,
                 decision_side_american=-110, decision_opposite_american=-110,
                 venue_status="verified_home_court", no_home_weight_replay_verified=True,
                 no_home_weight_probability=.5)
    return dict(value, **overrides)


def diagnostics(rows, minimum=2):
    return score(rows, min_holdout=minimum)["league_market_reports"][0]["corrective_diagnostics"]


class TestCorrectiveDiagnostics(unittest.TestCase):
    def test_compare_same_observations_and_reveal_midrange_gap(self):
        d=diagnostics([row(1),row(2),row(3,model_probability=.95,
                                        decision_quotes_available_at_forecast_verified=False)])
        self.assertEqual(d["vs_decision_time_no_vig"]["paired_samples"],2)
        self.assertEqual(d["vs_decision_time_no_vig"]["model"]["brier"],.4225)
        self.assertEqual(d["vs_decision_time_no_vig"]["comparator"]["brier"],.25)
        self.assertEqual(d["confidence_bands"][3]["overconfidence_points"],65.)
        self.assertIsNone(d["vs_closing_no_vig"]["model"])

    def test_guard_exact_contract_repeat_event_and_neutral_site(self):
        d=diagnostics([row(1),row(1),row(2,decision_exact_contract_verified=False,
                                        venue_status="neutral_site"),row(3)])
        self.assertEqual(d["distinct_single_observation_events"],2)
        self.assertEqual(d["vs_zero_home_weight"]["paired_samples"],1)
        self.assertIsNone(d["vs_zero_home_weight"]["comparator"])
        self.assertEqual(d["vs_decision_time_no_vig"]["paired_samples"],1)

    def test_prop_matchup_ablation_requires_verified_availability_and_defense(self):
        verified=dict(market_type="player_prop", point_in_time_defensive_matchup_verified=True,
                      pregame_player_availability_and_rotation_verified=True,
                      no_matchup_feature_replay_verified=True,no_matchup_feature_probability=.5)
        held=dict(verified,pregame_player_availability_and_rotation_verified=False)
        d=diagnostics([row(1,**verified),row(2,**held),row(3,**verified)])
        self.assertEqual(d["props_vs_no_defensive_matchup"]["paired_samples"],2)
        self.assertEqual(d["props_vs_no_defensive_matchup"]["comparator"]["brier"],.25)

    def test_reverse_movement_cannot_offer_pick(self):
        common=dict(event_id="E",market="spread",contract="-4",selection_id="H",sportsbook="DraftKings")
        now=datetime(2026,12,12,20,tzinfo=timezone.utc)
        o=dict(common,side="spread",line=-3,snapshot_utc="2026-12-12T18:00:00Z")
        c=dict(common,side="spread",line=-4,snapshot_utc="2026-12-12T19:59:00Z",start_utc="2026-12-12T21:00:00Z")
        s=dict(common,snapshot_utc=c["snapshot_utc"],ticket_fraction=.25,handle_fraction=.6)
        result=reverse_edge(o,c,s,now)
        self.assertTrue(result["reverse_candidate"])
        self.assertEqual(result["use"],"context_only")
        self.assertFalse(result["can_authorize_pick"])
        self.assertIsNone(result["expected_value"])
        self.assertEqual(result["status"],"HOLD")
