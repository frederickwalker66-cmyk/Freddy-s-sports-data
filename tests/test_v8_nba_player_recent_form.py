"""Player last-5/10 pregame features never contain unobserved or fresh finals."""
import unittest
from datetime import datetime, timedelta, timezone

from v8_nba_player_recent_form import build_player_form, SOURCE_PREFIX

ASOF = datetime(2026, 11, 13, 21, tzinfo=timezone.utc)
TIP = ASOF + timedelta(hours=3)


def row(day, *, value=20, dnp=False):
    start = datetime(2026, 11, day, 19, tzinfo=timezone.utc)
    return {
        "sport": "nba", "event_id": str(5000 + day), "player_id": "101",
        "team_id": "20", "source_url": SOURCE_PREFIX + str(5000 + day),
        "event_start_utc": start.isoformat(),
        "fetched_at_utc": (ASOF - timedelta(minutes=1)).isoformat(),
        "independently_verified_player_stats": False,
        "historical_prop_settlement_verified": False,
        "qualified_for_player_prop_training": False, "champion_001_modified": False,
        "did_not_play": dnp, "minutes": None if dnp else 30.0,
        "points": None if dnp else value, "rebounds": None if dnp else 8,
        "assists": None if dnp else 5, "threes_made": None if dnp else 2,
        "steals": None if dnp else 1, "blocks": None if dnp else 0,
    }


def target():
    return {"player_id": "101", "espn_event_id": "9000",
            "start_utc": TIP.isoformat()}


class NBAPlayerFeatureTests(unittest.TestCase):
    def test_last_five_and_ten_never_use_yesterdays_immature_result(self):
        history = [row(day, value=day) for day in range(1, 13)]
        report = build_player_form(history, [target()], ASOF.isoformat())
        p = report["players"]["9000:101"]
        self.assertEqual(report["excluded_history"]["result_not_matured_48h"], 1)
        self.assertEqual(p["player_last5"]["source_game_event_ids"],
                         [str(5000 + d) for d in range(7, 12)])
        self.assertEqual(p["player_last10"]["source_game_event_ids"],
                         [str(5000 + d) for d in range(2, 12)])
        self.assertEqual(p["player_last5"]["averages_when_every_selected_game_has_stat"]["points"], 9)
        self.assertTrue(p["player_last10"]["full_window"])
        self.assertIsNone(p["prop_probability"])
        self.assertEqual(report["certified_positive_ev_bets"], 0)
        modified = history[:-1] + [row(12, value=100)]
        other = build_player_form(modified, [target()], ASOF.isoformat())
        self.assertEqual(report["players"], other["players"])

    def test_corroborated_form_and_combos_do_not_fill_missing_games(self):
        history = [row(day, value=day) for day in range(7,12)]
        def corroborated(game):
            return dict(record_type="challenger_nba_player_two_publisher_research_review_only",
                source_observation_is_postgame=True, qualified_for_player_prop_training=False,
                historical_bookmaker_prop_settlement_verified=False, certified_prediction=False,
                bet_ready=False, champion_001_modified=False,
                crosscheck_status="two_source_player_stats_agree_research_only",
                espn_did_not_play=False, nba_official_played=True,
                espn_event_id=game["event_id"], espn_player_id="101", espn_team_id="20",
                nba_official_person_id="900", event_start_utc=game["event_start_utc"],
                two_source_observed_at_utc=game["fetched_at_utc"],
                source_pair_sha256={"espn":"a"*64,"nba":"b"*64},
                corroborated_stats_research_only={k:game[k] for k in ("points","rebounds","assists")})
        evidence=[corroborated(g) for g in history]
        out=build_player_form(history,[target()],ASOF.isoformat(),corroborated_rows=evidence)
        window=out["players"]["9000:101"]["player_last5"]
        self.assertEqual(window["combo_statistics_observed_sample"]["pra"]["mean"],22)
        self.assertAlmostEqual(window["combo_statistics_observed_sample"]["pra"]["sample_stddev"],1.581)
        self.assertEqual(window["two_source_matching_games"],5)
        self.assertEqual(window["two_source_combo_statistics_same_selected_games"]["pra"]["mean"],22)
        self.assertIsNone(window["two_source_averages_same_selected_games"]["minutes"])
        self.assertFalse(window["actual_consecutive_appearance_coverage_verified"])
        out=build_player_form(history,[target()],ASOF.isoformat(),corroborated_rows=evidence[:-1])
        window=out["players"]["9000:101"]["player_last5"]
        self.assertEqual(window["two_source_matching_games"],4)
        self.assertIsNone(window["two_source_combo_statistics_same_selected_games"]["pra"]["mean"])
        bad=dict(evidence[0],two_source_observed_at_utc=(ASOF+timedelta(minutes=1)).isoformat())
        with self.assertRaisesRegex(ValueError,"not_available_as_of"):
            build_player_form(history,[target()],ASOF.isoformat(),corroborated_rows=[bad])

    def test_scrambled_rows_cannot_enter_player_form(self):
        with self.assertRaisesRegex(ValueError,"quarantined"):
            build_player_form([dict(row(9), feature_provider="SportsDataIO")],[target()],ASOF.isoformat())

    def test_form_matchup_review_uses_exact_corrobated_windows(self):
        from v8_nba_player_recent_form import matchup_form_review
        history=[row(day,value=day) for day in range(2,12)]
        evidence=[dict(record_type="challenger_nba_player_two_publisher_research_review_only",
            source_observation_is_postgame=True,qualified_for_player_prop_training=False,
            historical_bookmaker_prop_settlement_verified=False,certified_prediction=False,
            bet_ready=False,champion_001_modified=False,
            crosscheck_status="two_source_player_stats_agree_research_only",
            espn_did_not_play=False,nba_official_played=True,espn_event_id=g["event_id"],
            espn_player_id="101",espn_team_id="20",nba_official_person_id="900",
            event_start_utc=g["event_start_utc"],two_source_observed_at_utc=g["fetched_at_utc"],
            source_pair_sha256={"espn":"a"*64,"nba":"b"*64},
            corroborated_stats_research_only={"points":g["points"],"rebounds":8,"assists":5})
            for g in history]
        candidate=dict(market="player_prop",contract="points_over",event_id="9000",
            person_id="900",team_id="20",opponent_team_id="21",
            snapshot_utc=ASOF.isoformat(),start_utc=TIP.isoformat(),
            features={"last_5":9,"last_10":6.5,"minutes":32,"usage":25})
        block={k:candidate[k] for k in ("event_id","person_id","team_id","opponent_team_id","contract")}
        block.update(identity_crosswalk_reviewed=True,identity_crosswalk_sha256="c"*64,
            espn_event_id="9000",espn_player_id="101",espn_team_id="20",nba_person_id="900",
            as_of_utc=ASOF.isoformat(),box_rows=history,corroborated_rows=evidence)
        candidate["player_form_evidence"]=block
        ctx=dict(ctx_opponent_def_rating=110,ctx_positional_allowed_ratio=1.05,
                 ctx_team_back_to_back=0,ctx_rest_advantage_days=1)
        ready={"status":"REVIEW_ATTESTED_ONLY"}
        out=matchup_form_review(candidate,ctx,ready)
        self.assertEqual(out["status"],"REVIEW_ATTESTED_MATCHUP_DIAGNOSTIC_ONLY")
        self.assertEqual(out["observed_form_difference"],2.5)
        self.assertEqual(out["exact_line_review"]["status"],"HOLD")
        self.assertIsNone(out["exact_line_review"]["predictive_probability"])
        self.assertFalse(out["probability_replaced"])
        self.assertFalse(out["actual_consecutive_appearance_coverage_verified"])
        self.assertEqual(matchup_form_review(candidate,{},ready)["status"],"HOLD")
        candidate["features"]["last_5"]=20
        self.assertEqual(matchup_form_review(candidate,ctx,ready)["blocker"],"model_form_feature_mismatch")
        candidate["features"]["last_5"]=9
        block["corroborated_rows"]=evidence[:-1]
        self.assertEqual(matchup_form_review(candidate,ctx,ready)["blocker"],"incomplete_same_player_corroborated_form")

    def test_streak_and_boundary_review_is_not_a_probability(self):
        # Synthetic, 20 fully corroborated observations. Recent ten all hit,
        # but six barely clear the line and preceding ten achieved one hit.
        history, evidence = [], []
        values = [2]*9 + [3] + [3]*6 + [4]*4
        for i, value in enumerate(values):
            g = row(1)
            start = ASOF-timedelta(days=22-i)
            g.update(event_start_utc=start.isoformat(), event_id=str(6000+i),
                     source_url=SOURCE_PREFIX+str(6000+i), rebounds=value)
            history.append(g)
            evidence.append(dict(record_type="challenger_nba_player_two_publisher_research_review_only",
                source_observation_is_postgame=True,qualified_for_player_prop_training=False,
                historical_bookmaker_prop_settlement_verified=False,certified_prediction=False,
                bet_ready=False,champion_001_modified=False,
                crosscheck_status="two_source_player_stats_agree_research_only",
                espn_did_not_play=False,nba_official_played=True,
                espn_event_id=g["event_id"],espn_player_id="101",espn_team_id="20",
                nba_official_person_id="900",event_start_utc=g["event_start_utc"],
                two_source_observed_at_utc=g["fetched_at_utc"],
                source_pair_sha256={"espn":"a"*64,"nba":"b"*64},
                corroborated_stats_research_only={"rebounds":value,"points":20,"assists":5}))
        spec = dict(target(),market="player_prop",contract="rebounds_over",line=2.5)
        def review(spec, evidence):
            return build_player_form(history,[spec],ASOF.isoformat(),
                corroborated_rows=evidence)["players"]["9000:101"]["exact_line_review"]
        r = review(spec,evidence)
        w = r["observed_windows"]
        self.assertEqual(w["last10_observed"]["hit_count"],10)
        self.assertEqual(w["last10_observed"]["boundary_hit_count"],6)
        self.assertEqual(w["last10_observed"]["one_unit_tougher_hit_count"],4)
        self.assertEqual(w["preceding10_observed"]["hit_count"],1)
        self.assertEqual(w["last20_observed"]["hit_count"],11)
        self.assertEqual(r["last10_minus_preceding10_observed_hit_fraction"],.9)
        self.assertIsNone(r["predictive_probability"])
        self.assertFalse(r["shortlist_eligible"])
        self.assertEqual(r["status"],"HOLD")
        self.assertIsNone(review(spec,evidence[:-1])["observed_windows"]["last10_observed"]["hit_count"])
        under = review(dict(spec,contract="rebounds_under"),evidence)["observed_windows"]
        self.assertEqual(under["last20_observed"]["hit_count"],9)
        self.assertEqual(under["last20_observed"]["boundary_hit_count"],9)
        combo=review(dict(spec,market="player_combo",contract="pra_over",line=27.5),evidence)
        self.assertEqual(combo["observed_windows"]["last10_observed"]["hit_count"],10)
        bad=review(dict(spec,line=3),evidence)
        self.assertEqual(bad["blocker"],"missing_or_invalid_half_point_line")

    def test_missing_or_dnp_does_not_pad_window(self):
        report = build_player_form([row(9), row(10, dnp=True), row(11)],
                                   [target()], ASOF.isoformat())
        p = report["players"]["9000:101"]
        self.assertEqual(p["player_last5"]["matured_appearances_available"], 2)
        self.assertFalse(p["player_last5"]["full_window"])
        self.assertEqual(report["excluded_history"]["DNP_not_an_appearance"], 1)
        no_stat = row(9)
        no_stat["threes_made"] = None
        form = build_player_form([no_stat], [target()], ASOF.isoformat())
        self.assertIsNone(form["players"]["9000:101"]["player_last5"]
                          ["averages_when_every_selected_game_has_stat"]["threes_made"])

    def test_bad_receipt_and_fake_verification_rejected(self):
        future = row(9)
        future["fetched_at_utc"] = (ASOF + timedelta(minutes=1)).isoformat()
        with self.assertRaisesRegex(ValueError, "observed_after_forecast"):
            build_player_form([future], [target()], ASOF.isoformat())
        x = row(9)
        x["qualified_for_player_prop_training"] = True
        with self.assertRaisesRegex(ValueError, "untrusted_NBA_player_box_row"):
            build_player_form([x], [target()], ASOF.isoformat())
        with self.assertRaisesRegex(ValueError, "duplicate_ESPN_player_game_box"):
            build_player_form([row(9), row(9)], [target()], ASOF.isoformat())

    def test_full_nba_slate_can_stage_more_than_100_unverified_candidates(self):
        many = [{"player_id": str(i + 1000), "espn_event_id": "9000",
                 "start_utc": TIP.isoformat()} for i in range(180)]
        x = build_player_form([], many, ASOF.isoformat())
        self.assertEqual(x["target_count"], 180)
        self.assertEqual(x["certified_positive_ev_bets"], 0)
        self.assertTrue(all(not player["player_last5"]["full_window"]
                            for player in x["players"].values()))
        over_cap = [{"player_id": str(i + 1000), "espn_event_id": "9000",
                     "start_utc": TIP.isoformat()} for i in range(401)]
        with self.assertRaisesRegex(ValueError, "input_budget_exceeded"):
            build_player_form([], over_cap, ASOF.isoformat())

    def test_missing_game_date_explicitly_excluded_and_duplicate_target_blocked(self):
        x = row(9)
        x["event_start_utc"] = None
        report = build_player_form([x], [target()], ASOF.isoformat())
        self.assertEqual(report["excluded_history"]["missing_independent_source_event_start"], 1)
        self.assertEqual(report["players"]["9000:101"]["player_last10"]["matured_appearances_available"], 0)
        with self.assertRaisesRegex(ValueError, "duplicate_NBA_target_identity"):
            build_player_form([], [target(), target()], ASOF.isoformat())


if __name__ == "__main__":
    unittest.main()
