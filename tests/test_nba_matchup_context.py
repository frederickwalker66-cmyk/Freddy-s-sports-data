"""Synthetic fixtures test derivation/gating, not real-world predictive skill."""
import copy
from datetime import datetime, timedelta, timezone
import unittest

from challenger_nba_matchup_context import VERSION, derive_matchup_features
from challenger_market_probability import train_market, score_future_market
from challenger_nba_probability import digest, train_engine
from research.nba_player_rotation import VERSION as ROTATION_VERSION, player_position_matchup_review
from v8_nba_training_intake import market_feature_review

UTC = timezone.utc
START = datetime(2026, 12, 12, 1, tzinfo=UTC)
SHA = "a" * 64


def fixture(start=START, event="game", market="player_prop"):
    snap = start - timedelta(hours=2)
    def team(id, gaps, rating):
        return dict(team_id=id, source_sha256=SHA, as_of_utc=snap.isoformat(),
                    schedule_complete=True, coverage_start_utc=(start-timedelta(days=14)).isoformat(),
                    defensive_rating_per_100=rating, defense_sample_games=10,
                    prior_games=[dict(event_id=f"{id}-{gap}", team_id=id, status="final",
                                      start_utc=(start-timedelta(days=gap)).isoformat(),
                                      final_observed_utc=(start-timedelta(days=gap)+timedelta(hours=3)).isoformat())
                                 for gap in gaps])
    context = dict(event_id=event, contract="points_over", team=team("home", [1, 3], 111),
                   opponent=team("away", [3, 6], 116),
                   position_defense=dict(source_sha256=SHA, as_of_utc=snap.isoformat(),
                     person_id="player", team_id="home", opponent_team_id="away",
                     position="SG", contract="points_over", roster_position_reviewed=True,
                     unit="stat_per_100_possessions", sample_games=12, opponent_allowed=24, league_allowed=20,
                     position_basis="historical_game_specific_single_position",
                     target_position_basis="pregame_role_reviewed",
                     fallback_position_assignments=0, multi_position_double_counting=False,
                     assignment_coverage_complete=True,
                     rate_method="sum_stat_per_100_opponent_offensive_possessions",
                     denominator_basis="reviewed_actual_possessions", league_team_count=30,
                     assignment_source_sha256=SHA, league_baseline_source_sha256=SHA,
                     possession_source_sha256=SHA,
                     window_start_utc=(snap-timedelta(days=30)).isoformat(),
                     window_end_utc=(snap-timedelta(days=1)).isoformat(),
                     baseline_window_start_utc=(snap-timedelta(days=30)).isoformat(),
                     baseline_window_end_utc=(snap-timedelta(days=1)).isoformat(),
                     baseline_rate_method="sum_stat_per_100_opponent_offensive_possessions",
                     baseline_position_basis="historical_game_specific_single_position",
                     league_sample_team_games=360, opponent_stat_total=288,
                     opponent_offensive_possessions=1200, league_stat_total=7200,
                     league_offensive_possessions=36000))
    return dict(context_version=VERSION, matchup_context=context, league="nba", market=market,
                event_id=event, team_id="home", opponent_team_id="away", home_team_id="home",
                away_team_id="away", person_id="player", contract="points_over",
                snapshot_utc=snap.isoformat(), start_utc=start.isoformat(),
                postgame_ticket=False, line=19.5,
                features=dict(minutes=30, usage=24, last_5=21, last_10=20, opponent_defense=116, availability=1))

def with_position_lineup(row):
    position = row["matchup_context"]["position_defense"]
    snap = row["snapshot_utc"]
    position.update(rotation_snapshot_sha256="c"*64, target_position_as_of_utc=snap,
                    position_stat=row["contract"].rsplit("_", 1)[0])
    row["nba_rotation_evidence"] = {
        "version": ROTATION_VERSION,
        "current": {"team_id": row["team_id"], "event_id": row["event_id"],
                    "start_utc": row["start_utc"], "as_of_utc": snap,
                    "source_sha256": "c"*64, "rotation_coverage_reviewed": True,
                    "rotation": [
                        dict(person_id=row["person_id"], role="starter", position=position["position"],
                             position_assignment_reviewed=True),
                        *[dict(person_id=f"teammate-{i}", role="starter") for i in range(4)]
                    ]}}
    return row


class MatchupContextTests(unittest.TestCase):
    def test_rest_and_position(self):
        values = derive_matchup_features(fixture(), market="player_prop")
        self.assertEqual(values["ctx_team_back_to_back"], 1)
        self.assertEqual(values["ctx_opponent_back_to_back"], 0)
        self.assertEqual(values["ctx_team_three_in_four"], 1)
        self.assertEqual(values["ctx_rest_advantage_days"], -2)
        self.assertEqual(values["ctx_hours_since_tip_advantage"], -48)
        self.assertEqual(values["ctx_positional_allowed_ratio"], 1.2)
        self.assertEqual(values["ctx_position_SG"], 1)
        self.assertEqual(values["ctx_opponent_def_rating"], 116)

    def test_current_role_binds_the_exact_stat_and_position(self):
        row = with_position_lineup(fixture())
        features = derive_matchup_features(row, market="player_prop")
        result = player_position_matchup_review(row, features, now=START-timedelta(hours=2))
        self.assertEqual(result["position"], "SG")
        self.assertEqual(result["stat"], "points")
        self.assertEqual(result["allowed_vs_league_ratio"], 1.2)
        self.assertEqual(result["opponent_sample_games"], 12)
        self.assertEqual(result["scope"], "team_vs_position_not_named_defender")

    def test_position_matchup_holds_after_role_or_lineup_changes(self):
        for change in ("position", "digest", "uncertain", "stat", "time"):
            with self.subTest(change=change):
                row = with_position_lineup(fixture())
                features = derive_matchup_features(row, market="player_prop")
                packet = row["nba_rotation_evidence"]["current"]
                role = row["matchup_context"]["position_defense"]
                if change == "position":
                    packet["rotation"][0]["position"] = "SF"
                elif change == "digest":
                    packet["source_sha256"] = "e"*64
                elif change == "stat":
                    role["position_stat"] = "assists"
                elif change == "time":
                    role["target_position_as_of_utc"] = (START-timedelta(hours=3)).isoformat()
                else:
                    packet["rotation"][0]["position_assignment_reviewed"] = False
                out = player_position_matchup_review(row, features, now=START-timedelta(hours=2))
                self.assertEqual(out["status"], "HOLD")

    def test_full_reviewed_window_emits_profile_without_changing_features(self):
        from test_challenger_nba_position_aggregation import T, window
        row = fixture(start=T+timedelta(days=5,hours=4))
        row.update(team_id="0", home_team_id="0", opponent_team_id="15", away_team_id="15")
        context = row["matchup_context"]
        block = context.pop("position_defense")
        for name, key in (("team", "0"), ("opponent", "15")):
            context[name]["team_id"] = key
            for game in context[name]["prior_games"]:
                game["team_id"] = key
        context["reviewed_position_window"] = window()
        context["target_position_role"] = {
            **{k: row[k] for k in ("event_id", "team_id", "opponent_team_id", "person_id", "contract")},
            "position": "SG", "position_stat": "points", "source_sha256": SHA,
            "as_of_utc": row["snapshot_utc"], "roster_position_reviewed": True,
            "target_position_basis": block["target_position_basis"]}
        profile = {}
        features = derive_matchup_features(row, market="player_prop", defense_profile=profile)
        self.assertEqual(features, derive_matchup_features(row, market="player_prop"))
        self.assertEqual(len(profile["rows"]), 5)
        self.assertEqual(profile["rows"][1]["allowed_vs_league_ratio"],
                         features["ctx_positional_allowed_ratio"])

    def test_team_markets_do_not_require_position(self):
        row = fixture(market="spread")
        del row["matchup_context"]["position_defense"]
        result = derive_matchup_features(row, market="spread")
        self.assertNotIn("ctx_position_SG", result)
        self.assertEqual(result["ctx_rest_advantage_days"], -2)

    def test_missing_future_stale_duplicate_mismatched_evidence_rejected(self):
        edits = [
            lambda r: r["matchup_context"]["team"].update(schedule_complete=False),
            lambda r: r["matchup_context"]["team"].update(coverage_start_utc=r["snapshot_utc"]),
            lambda r: r["matchup_context"]["team"].update(as_of_utc=r["start_utc"]),
            lambda r: r["matchup_context"]["team"].update(defense_sample_games=2),
            lambda r: r["matchup_context"]["team"]["prior_games"][0].update(event_id=r["event_id"]),
            lambda r: r["matchup_context"]["team"]["prior_games"][0].update(final_observed_utc=r["start_utc"]),
            lambda r: r["matchup_context"]["team"]["prior_games"].append(r["matchup_context"]["team"]["prior_games"][0]),
            lambda r: r["matchup_context"]["position_defense"].update(person_id="wrong"),
            lambda r: r["matchup_context"]["position_defense"].update(team_id="away"),
            lambda r: r["matchup_context"]["position_defense"].update(position="G"),
            lambda r: r["matchup_context"]["position_defense"].update(contract="rebounds_over"),
            lambda r: r["matchup_context"]["position_defense"].update(league_allowed=0),
            lambda r: r["matchup_context"]["position_defense"].update(position_basis="current_roster"),
            lambda r: r["matchup_context"]["position_defense"].update(fallback_position_assignments=1),
            lambda r: r["matchup_context"]["position_defense"].update(multi_position_double_counting=True),
            lambda r: r["matchup_context"]["position_defense"].update(denominator_basis="per_game"),
            lambda r: r["matchup_context"]["position_defense"].update(league_team_count=29),
            lambda r: r["matchup_context"]["position_defense"].update(baseline_window_end_utc=r["snapshot_utc"]),
            lambda r: r["matchup_context"]["position_defense"].update(opponent_stat_total=289),
            lambda r: r["matchup_context"]["position_defense"].update(possession_source_sha256="missing"),
            lambda r: r["matchup_context"]["position_defense"].update(assignment_coverage_complete=False),
            lambda r: r.update(away_team_id="wrong"),
        ]
        for i, edit in enumerate(edits):
            with self.subTest(i=i):
                row = fixture()
                edit(row)
                with self.assertRaises(ValueError):
                    derive_matchup_features(row, market="player_prop")

    def test_market_intake_and_no_direct_feature_injection(self):
        row = fixture()
        now = START-timedelta(hours=1)
        self.assertEqual(market_feature_review([row], now, prospective=True)["counts"]["player_prop_schema_screened"], 1)
        row["features"]["ctx_team_rest_days"] = 30
        self.assertEqual(market_feature_review([row], now, prospective=True)["counts"]["rejected"], 1)

    def test_market_scoring_derives_context_and_stays_hold(self):
        row = fixture()
        snap = START-timedelta(hours=2)
        now = snap+timedelta(minutes=2)
        row.update(odds_snapshot_utc=snap.isoformat(), features_asof_utc=snap.isoformat(),
                   availability_checked_at_utc=snap.isoformat(), availability_reviewed=True,
                   sportsbook="DraftKings", feature_snapshot_sha256=SHA, odds_snapshot_sha256=SHA,
                   american_odds=-110, selection_id="selection")
        names = sorted(set(row["features"]) | set(derive_matchup_features(row, market="player_prop")) | {"line"})
        model = dict(market="player_prop", contract="points_over", context_version=VERSION,
                     lane="Challenger-001", champion_001_modified=False, trained_at_utc=(snap-timedelta(days=1)).isoformat(),
                     fit=dict(features=names, means=[0]*len(names), standard_deviations=[1]*len(names),
                              coefficients=[0]*(len(names)+1)))
        model["artifact_sha256"] = digest(model)
        without_lineup = score_future_market(model, row, now)
        self.assertIsNone(without_lineup["research_probability"])
        self.assertEqual(without_lineup["player_position_matchup"]["status"], "HOLD")
        score = score_future_market(model, with_position_lineup(row), now)
        self.assertEqual(score["status"], "HOLD")
        self.assertEqual(score["research_probability"], 0.5)
        self.assertEqual(score["player_position_matchup"]["position"], "SG")
        self.assertEqual(score["opponent_defense_by_position"]["blocker"], "full_reviewed_position_window_missing")
        self.assertFalse(score["certified_prediction"])
        self.assertEqual(score["wager_stake"], 0)
        del row["matchup_context"]
        with self.assertRaises(ValueError):
            score_future_market(model, row, now)

    def test_no_mixing_legacy_and_context_rows(self):
        row = fixture()
        row.update(independent_asof_review=True, independent_outcome_review=True,
                   feature_snapshot_sha256=SHA, outcome_snapshot_sha256=SHA,
                   outcome=1, outcome_verified_at_utc=(START+timedelta(hours=3)).isoformat())
        now = START+timedelta(days=1)
        report, model = train_market([row], "player_prop", "points_over", now)
        self.assertEqual(report["review_attested_rows"], 0)
        self.assertIsNone(model)
        report, model = train_market([row], "player_prop", "points_over", now, context_version=VERSION)
        self.assertEqual(report["review_attested_rows"], 1)
        self.assertIsNone(model)

    def test_moneyline_context_is_home_oriented(self):
        row = fixture()
        row["home_team_id"] = "away"
        with self.assertRaises(ValueError):
            derive_matchup_features(row, market="moneyline")

    def test_moneyline_training_context_and_legacy_cohorts_separate(self):
        row = fixture()
        row.update(market_type="moneyline", selection_type="home",
                   features_asof_utc=row["snapshot_utc"],
                   event_source_url="https://example.org/event",
                   feature_source_url="https://example.org/features",
                   outcome_source_url="https://example.org/result",
                   qualified_for_challenger_backtest=True, independent_asof_review=True,
                   independent_outcome_review=True, feature_snapshot_sha256=SHA,
                   outcome_snapshot_sha256=SHA, outcome=1,
                   outcome_verified_at_utc=(START+timedelta(hours=3)).isoformat(),
                   features=dict(pregame_away_prior_margin_avg=1, pregame_home_prior_margin_avg=2,
                                 pregame_away_prior_win_rate=.5, pregame_home_prior_win_rate=.6))
        now = START+timedelta(days=1)
        report, model = train_engine([row], now)
        self.assertEqual(report["rows_review_attested_and_settled"], 0)
        report, model = train_engine([row], now, context_version=VERSION)
        self.assertEqual(report["rows_review_attested_and_settled"], 1)
        self.assertIsNone(model)


if __name__ == "__main__":
    unittest.main()
