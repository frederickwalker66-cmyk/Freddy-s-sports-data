"""Offline, deterministic prospective pregame evidence safety tests."""
import unittest
from datetime import datetime, timezone, timedelta
from challenger_prospective_pregame import (
    LEAGUES, build, team_form, validated_odds, name_key,
)

NOW = datetime(2026, 10, 29, 21, 30, tzinfo=timezone.utc)
START = "2026-10-30T00:00:00Z"


def schedule():
    return {
        "collected_at_utc": "2026-10-29T21:29:00Z",
        "events": [{"league": "nba", "home_team": "Atlanta Hawks",
                    "away_team": "Cleveland Cavaliers",
                    "start_utc": START, "status": "scheduled",
                    "provider_game_id": "401001",
                    "source_url": "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates=20261029",
                    "observed_at_utc": "2026-10-29T21:29:00Z"}],
        "sources": {"nba": {"status": "retrieved"}},
    }


def odds():
    return {"source": "sharpapi_rest", "sportsbook": "draftkings",
            "certified_prediction": False, "model_probability": None,
            "league": "nba", "home_team": "Atlanta Hawks",
            "away_team": "Cleveland Cavaliers", "event_id": "sharp:88",
            "market_type": "moneyline", "selection_type": "home",
            "selection": "Atlanta Hawks", "odds_american": -130, "line": None,
            "timestamp": "2026-10-29T21:25:00Z",
            "recorded_at": "2026-10-29T21:26:00Z",
            "event_start_time": START}


def history():
    rows = []
    for team, opponent, home in (("Atlanta Hawks", "Orlando Magic", True),
                                  ("Atlanta Hawks", "Chicago Bulls", False),
                                  ("Atlanta Hawks", "Toronto Raptors", True),
                                  ("Cleveland Cavaliers", "Miami Heat", True),
                                  ("Cleveland Cavaliers", "Boston Celtics", False),
                                  ("Cleveland Cavaliers", "Brooklyn Nets", True)):
        n = len(rows)
        day = datetime(2026, 10, 15, tzinfo=timezone.utc) + timedelta(days=n)
        rows.append({
            "league": "nba", "season_type": 2, "record_type": "historical_completed_game_research",
            "outcome_source": "espn_public_scoreboard",
            "champion_001_modified": False,
            "home_team": team if home else opponent,
            "away_team": opponent if home else team,
            "home_score": 105 if home else 94, "away_score": 98 if home else 110,
            "event_start_utc": day.isoformat(),
            "retrieved_at_utc": "2026-10-29T21:29:40Z",
            "espn_event_id": str(n + 100),
            "source_url": "https://site.api.espn.com/record" + str(n),
        })
    return rows


class ProspectiveTests(unittest.TestCase):
    def test_all_eight_leagues_present_in_report_no_phantom_games(self):
        records, report = build({"collected_at_utc": "2026-10-29T21:00:00Z",
                                 "events": []}, [], [], None, NOW)
        self.assertEqual(records, [])
        self.assertEqual(set(report["by_league"]), set(LEAGUES))
        self.assertEqual(report["verified_historical_training_examples"], 0)
        self.assertEqual(report["bet_ready_selections"], 0)

    def test_links_current_odds_but_never_certifies(self):
        item, report = build(schedule(), history(), [odds()], {
            "retrieved_at_utc": "2026-10-29T20:00:00Z",
            "sources": {"nba": {"status": "evidence_downloaded"}},
            "champion_001_modified": False, "model_probabilities_generated": 0,
            "player_props_cleared": 0,
        }, NOW)
        self.assertEqual(len(item), 1)
        row = item[0]
        self.assertTrue(row["team_form_available_for_both_teams"])
        self.assertEqual(len(row["odds_observations"]), 1)
        self.assertTrue(row["league_source_scan_before_event"])
        self.assertFalse(row["player_level_status_parsed_and_verified"])
        self.assertFalse(row["draftkings_direct_checkout_verified"])
        self.assertIsNone(row["model_probability"])
        self.assertFalse(row["qualified_for_challenger_backtest"])
        self.assertEqual(report["verified_historical_training_examples"], 0)
        self.assertEqual(report["certified_champion_001_predictions"], 0)

    def test_nba_moneyline_requires_one_current_main_quote_on_each_side(self):
        h = dict(odds(), record_type="pregame_odds_observation",
                 is_player_prop=False, is_alternate_line=False, is_main_line=True,
                 odds_decimal=1 + 100 / 130)
        a = dict(h, selection_type="away", selection="Cleveland Cavaliers",
                 odds_american=110, odds_decimal=2.1)
        def result(rows):
            _, report = build(schedule(), [], rows, None, NOW)
            gate = report["nba_moneyline_research_readiness"]
            self.assertFalse(gate["direct_draftkings_checkout_verified"])
            self.assertFalse(gate["bet_ready"])
            return gate["status_by_espn_event_id"]["401001"]
        self.assertEqual(result([h, a]), "paired_aggregator_only")
        self.assertEqual(result([h]), "missing_side")
        self.assertEqual(result([h, a, a]), "duplicate_side")
        self.assertEqual(result([h, dict(a, event_id="sharp:other")]), "ambiguous_provider_events")
        self.assertEqual(result([h, dict(a, is_main_line=False)]), "missing_side")
        self.assertEqual(result([h, dict(a, recorded_at="2026-10-29T21:30:00Z")]), "inconsistent_pair")
        self.assertEqual(result([h, dict(a, timestamp="2026-10-29T21:00:00Z",
                                         recorded_at="2026-10-29T21:02:00Z")]), "missing_side")

    def test_post_start_quotes_and_pregame_snapshot_rejected(self):
        a = odds()
        a["recorded_at"] = "2026-10-30T00:00:01Z"
        self.assertIsNotNone(validated_odds(a, NOW)[1])
        records, report = build(schedule(), [], [a], None, NOW)
        self.assertEqual(len(records[0]["odds_observations"]), 0)
        self.assertNotEqual(report["quotes_rejected_or_unlinked"], {})
        s = schedule()
        s["events"][0]["start_utc"] = "2026-10-29T21:00:00Z"
        records, _ = build(s, [], [], None, NOW)
        self.assertEqual(records, [])

    def test_missing_player_evidence_never_clears_props(self):
        a = odds()
        a["market_type"] = "player_points"
        a["selection"] = "Example Player Over"
        a["player_id"] = "987"
        rows, report = build(schedule(), [], [a], None, NOW)
        self.assertEqual(rows[0]["odds_observations"][0]["player_available_verified"], False)
        self.assertEqual(report["verified_player_availability_entries"], 0)

    def test_ambiguous_duplicate_schedule_is_rejected(self):
        s = schedule()
        s["events"].append(dict(s["events"][0]))
        with self.assertRaises(ValueError):
            build(s, [], [], None, NOW)

    def test_preseason_and_untyped_results_cannot_influence_nba_team_form(self):
        sample=history()
        for g in sample:
            g["season_type"]=1
        self.assertIsNone(team_form(sample,"atlanta hawks",
                                   datetime.fromisoformat(START.replace("Z","+00:00")),NOW))
        for g in sample:
            del g["season_type"]
        self.assertIsNone(team_form(sample,"atlanta hawks",
                                   datetime.fromisoformat(START.replace("Z","+00:00")),NOW))

    def test_partial_team_history_is_unknown_not_zero(self):
        self.assertIsNone(team_form([], "atlanta hawks", datetime.fromisoformat(START.replace("Z","+00:00")), NOW))
        rows, _ = build(schedule(), history()[:4], [], None, NOW)
        self.assertFalse(rows[0]["team_form_available_for_both_teams"])

    def test_rejects_bad_source_and_future_quote(self):
        a = odds()
        a["source"] = "fake_source"
        self.assertEqual(validated_odds(a, NOW)[1], "not_quarantined_draftkings_research")
        a = odds()
        a["timestamp"] = "2026-10-29T21:29:00Z"
        self.assertIsNotNone(validated_odds(a, NOW)[1])

    def test_no_future_completed_scores_or_post_start_retrieval(self):
        a = history()
        a[0]["retrieved_at_utc"] = "2026-10-30T01:00:00Z"
        self.assertIsNone(team_form(a[:3], "atlanta hawks", datetime.fromisoformat(START.replace("Z","+00:00")), NOW))

    def test_bad_official_evidence_fails_closed(self):
        with self.assertRaises(ValueError):
            build(schedule(), [], [], {
                "retrieved_at_utc": "2026-10-29T20:00:00Z",
                "champion_001_modified": True,
                "model_probabilities_generated": 0, "player_props_cleared": 0
            }, NOW)

    def test_explicit_nba_clippers_display_name_alias_only(self):
        s = schedule()
        s["events"][0]["home_team"] = "Los Angeles Clippers"
        a = odds()
        a["home_team"] = "LA Clippers"
        rows, report = build(s, [], [a], None, NOW)
        self.assertEqual(len(rows[0]["odds_observations"]), 1)
        self.assertEqual(report["event_match_rejections_by_cause"], {})
        self.assertEqual(report["bet_ready_selections"], 0)
        self.assertFalse(rows[0]["odds_observations"][0]["direct_draftkings_checkout_verified"])

        a["home_team"] = "Clippers"  # nickname alone must not match
        rows, report = build(s, [], [a], None, NOW)
        self.assertEqual(len(rows[0]["odds_observations"]), 0)
        self.assertEqual(report["event_match_rejections_by_cause"],
                         {"team_pair_absent_from_future_espn_schedule": 1})

    def test_nba_clock_disagreement_is_diagnostic_not_promotion(self):
        a = odds()
        a["event_start_time"] = "2026-10-30T00:10:00Z"
        rows, report = build(schedule(), [], [a], None, NOW)
        self.assertEqual(len(rows[0]["odds_observations"]), 0)
        self.assertEqual(report["event_match_rejections_by_cause"],
                         {"provider_and_espn_start_disagree": 1})
        self.assertEqual(report["event_match_max_clock_difference_seconds"], 60)
        self.assertEqual(report["event_match_autogenerated_or_guessed_ids"], 0)
        self.assertFalse(report["event_match_research_only_time_mismatches"][0]["promoted_to_match"])

    def test_event_match_missing_future_schedule_has_distinct_reason(self):
        s = schedule()
        s["events"] = []
        rows, report = build(s, [], [odds()], None, NOW)
        self.assertEqual(rows, [])
        self.assertEqual(report["quotes_rejected_or_unlinked"],
                         {"event_not_uniquely_matched": 1})
        self.assertEqual(report["event_match_rejections_by_cause"],
                         {"no_future_espn_league_schedule": 1})

    def test_provider_event_id_cannot_identify_two_games(self):
        s = schedule()
        second = dict(s["events"][0], provider_game_id="401002",
                      home_team="Boston Celtics", away_team="Brooklyn Nets")
        s["events"].append(second)
        a = odds()
        b = odds()
        b["home_team"] = "Boston Celtics"
        b["away_team"] = "Brooklyn Nets"
        # Same provider event ID reused for two distinct, otherwise valid games.
        rows, report = build(s, [], [a, b], None, NOW)
        self.assertEqual(sum(len(x["odds_observations"]) for x in rows), 0)
        self.assertEqual(report["event_match_rejections_by_cause"],
                         {"conflicting_provider_event_identity": 2})
        self.assertEqual(report["bet_ready_selections"], 0)

    def test_reversed_home_away_cannot_match(self):
        a = odds()
        a["home_team"] = "Cleveland Cavaliers"
        a["away_team"] = "Atlanta Hawks"
        rows, report = build(schedule(), [], [a], None, NOW)
        self.assertEqual(len(rows[0]["odds_observations"]), 0)
        self.assertEqual(report["event_match_rejections_by_cause"],
                         {"home_away_reversed": 1})

    def test_team_name_normalization_is_not_nickname_guessing(self):
        self.assertEqual(name_key("  Atlanta--Hawks"), "atlanta hawks")
        self.assertNotEqual(name_key("Atlanta Hawks"), name_key("Hawks"))

    def test_all_sport_lineage_replays_actual_historical_source_observations(self):
        from challenger_all_sports_feature_lineage import build_lineage
        rows, _ = build(schedule(), history(), [], None, NOW)
        lineage, audit = build_lineage(rows, history())
        self.assertEqual(len(lineage), 1)
        self.assertTrue(lineage[0]["both_team_forms_reproduced"])
        self.assertEqual(len(lineage[0]["home"]["source_rows"]), 3)
        self.assertEqual(len(lineage[0]["away"]["source_rows"]), 3)
        self.assertEqual(
            lineage[0]["home"]["source_rows"][0]["source_observed_at_utc"],
            "2026-10-29T21:29:40+00:00")
        self.assertFalse(audit["historical_pregame_feature_provenance_independently_authenticated"])
        self.assertEqual(audit["qualified_training_rows"], 0)
        self.assertEqual(set(audit["by_league"]), set(LEAGUES))

    def test_lineage_rejects_timestamp_rewrite_and_wrong_feature(self):
        from challenger_all_sports_feature_lineage import build_lineage
        facts = history()
        rows, _ = build(schedule(), facts, [], None, NOW)
        corrupted = [dict(row) for row in facts]
        corrupted[0]["retrieved_at_utc"] = "2026-10-30T00:00:01Z"
        with self.assertRaisesRegex(ValueError, "not_observed_before_event"):
            build_lineage(rows, corrupted)
        rows[0]["home_team_form"]["win_rate"] = -0.3
        with self.assertRaisesRegex(ValueError, "does_not_reproduce"):
            build_lineage(rows, facts)

    def test_lineage_rejects_duplicate_and_handles_no_games(self):
        from challenger_all_sports_feature_lineage import build_lineage
        empty, report = build_lineage([], [])
        self.assertEqual(empty, [])
        self.assertEqual(len(report["by_league"]), 8)
        records, _ = build(schedule(), history(), [], None, NOW)
        with self.assertRaisesRegex(ValueError, "duplicate_or_missing_historical_event_id"):
            build_lineage(records, history() + [history()[0]])

    def test_opted_out_sports_game_odds_source_rejected(self):
        sample = odds()
        sample["source"] = "sportsgameodds_v2"
        self.assertEqual(validated_odds(sample, NOW)[1], "not_quarantined_draftkings_research")


if __name__ == "__main__":
    unittest.main()
