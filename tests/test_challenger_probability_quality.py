"""Synthetic probability-quality tests; no claims about real-world performance."""
from datetime import datetime, timedelta, timezone
import copy
import unittest

from challenger_probability_quality import (VERSION, implied, market_comparison,
    walk_forward, calibrate, count_bank, count_distribution)
from challenger_market_probability import train_market, score_future_market
from test_nba_matchup_context import with_position_lineup

UTC=timezone.utc
START=datetime(2024,1,1,20,tzinfo=UTC)
SHA="a"*64


def rows(n=320):
    out=[]
    for i in range(n):
        t=START+timedelta(days=i)
        count=7+i%5
        out.append(dict(event_id=str(i), league="nba", market="player_prop",
            contract="rebounds_over", person_id="synthetic-player", count_side="over",
            observed_count=count,count_outcome_reviewed=True,
            line=8.5,outcome=int(count>8.5),
            independent_asof_review=True,independent_outcome_review=True,
            feature_snapshot_sha256=SHA,outcome_snapshot_sha256=SHA,
            snapshot_utc=(t-timedelta(hours=1)).isoformat(),start_utc=t.isoformat(),
            outcome_verified_at_utc=(t+timedelta(hours=3)).isoformat(),
            postgame_ticket=False,
            features=dict(minutes=25+i%5,usage=20,last_5=8,last_10=9,
                          opponent_defense=110,availability=1)))
    return out


def quote(row):
    row=dict(row, sportsbook="DraftKings", selection_id="over",
             american_odds=-115, odds_snapshot_utc=row["snapshot_utc"],
             odds_snapshot_sha256=SHA)
    row["opposite_quote"]={k:row[k] for k in ("event_id","market","contract","line","sportsbook","odds_snapshot_utc")}
    row["opposite_quote"].update(selection_id="under",complement_of="over",
        american_odds=-115,odds_snapshot_sha256=SHA,same_binary_settlement_reviewed=True)
    return row


class QualityTests(unittest.TestCase):
    def test_devig(self):
        q=quote(rows(1)[0])
        result=market_comparison(q,.60)
        self.assertAlmostEqual(implied(-115),115/215)
        self.assertAlmostEqual(result["fair_market_probability"],.5)
        self.assertAlmostEqual(result["market_overround"],230/215-1)
        self.assertAlmostEqual(result["model_minus_fair_market"],.10)
        for field in ("line","event_id","sportsbook","odds_snapshot_utc","contract"):
            bad=copy.deepcopy(q)
            bad["opposite_quote"][field]="different"
            with self.assertRaises(ValueError):
                market_comparison(bad,.6)
        del q["opposite_quote"]
        self.assertIsNone(market_comparison(q,.6)["fair_market_probability"])

    def test_walk_forward_excludes_future_settled_outcomes(self):
        history=rows(240)
        # Early game whose outcome was only verified after all inner folds.
        history[0]["outcome_verified_at_utc"]=(START+timedelta(days=245)).isoformat()
        def fit(past,names):
            self.assertNotIn("0",{r["event_id"] for r in past})
            return {}
        report, calibration=walk_forward(history,[],fit,lambda _,x:.4+.02*(x["minutes"]-25))
        self.assertEqual(len(report["folds"]),3)
        self.assertIsNotNone(calibration)
        self.assertFalse(report["calibrator_fit_on_outer_holdout"])
        for fold in report["folds"]:
            self.assertLessEqual(fold["latest_training_outcome"],fold["earliest_snapshot"])
        self.assertLessEqual(calibrate(.2,calibration),calibrate(.8,calibration))

    def test_small_oof_holds(self):
        report, calibration=walk_forward(rows(20),[],lambda r,n:{},lambda m,x:.5)
        self.assertIsNone(calibration)
        self.assertEqual(report["status"],"HOLD_INSUFFICIENT_OOF")

    def test_count_distribution_discrete_and_person_specific(self):
        h=rows(60)
        for r in h:
            r["features"]["line"]=r["line"]
        names=sorted(h[0]["features"])
        bank=count_bank(h,names)
        model={"features":names,"standard_deviations":[1]*len(names)}
        candidate=h[-1]
        d=count_distribution(bank,model,candidate,candidate["features"])
        self.assertAlmostEqual(sum(d["mass"].values()),1)
        self.assertAlmostEqual(d["over_probability_research"]+d["under_probability_research"],1)
        self.assertIn("8",d["mass"])
        self.assertIn("9",d["mass"])
        low=count_distribution(bank,model,dict(candidate,line=7.5),candidate["features"])
        self.assertGreater(low["over_probability_research"],d["over_probability_research"])
        self.assertIsNone(count_distribution(bank,model,dict(candidate,person_id="wrong"),candidate["features"]))
        self.assertIsNone(d["joint_parlay_probability"])

    def test_fit_and_score_existing_market_runtime(self):
        h=rows()
        now=START+timedelta(days=321)
        report, model=train_market(h,"player_prop","rebounds_over",now,probability_quality=True)
        self.assertIsNotNone(model)
        self.assertEqual(model["probability_quality_version"],VERSION)
        self.assertFalse(report["untouched_holdout_calibration"]["holdout_used_to_fit_calibrator"])
        self.assertEqual(report["review_attested_count_bank_rows"],report["train_rows"])
        candidate=rows(322)[-1]
        snap=now+timedelta(hours=1)
        candidate.update(event_id="future", snapshot_utc=snap.isoformat(),
            start_utc=(snap+timedelta(hours=1)).isoformat(),features_asof_utc=snap.isoformat(),
            availability_checked_at_utc=snap.isoformat(),availability_reviewed=True)
        candidate=quote(candidate)
        result=score_future_market(model,candidate,snap+timedelta(minutes=1))
        self.assertEqual(result["status"],"HOLD")
        self.assertFalse(result["certified_prediction"])
        self.assertEqual(result["wager_stake"],0)
        self.assertAlmostEqual(result["fair_market_probability"],.5)
        self.assertAlmostEqual(result["research_ev"],result["research_probability"]/implied(-115)-1)
        self.assertIsNotNone(result["count_distribution_research_only"])
        candidate["features"]["money_pct"]=90
        with self.assertRaises(ValueError):
            score_future_market(model,candidate,snap+timedelta(minutes=1))



def contextual(row):
    """Synthetic, point-in-time fixture for the combined runtime."""
    from challenger_nba_matchup_context import VERSION as CONTEXT_VERSION
    start=datetime.fromisoformat(row["start_utc"])
    snap=datetime.fromisoformat(row["snapshot_utc"])
    def team(id,gaps,rating):
        return dict(team_id=id,source_sha256=SHA,as_of_utc=snap.isoformat(),
                    schedule_complete=True,coverage_start_utc=(start-timedelta(days=14)).isoformat(),
                    defensive_rating_per_100=rating,defense_sample_games=10,
                    prior_games=[dict(event_id=f'{row["event_id"]}-{id}-{gap}',team_id=id,
                                      status="final",start_utc=(start-timedelta(days=gap)).isoformat(),
                                      final_observed_utc=(start-timedelta(days=gap)+timedelta(hours=3)).isoformat())
                                 for gap in gaps])
    row.update(context_version=CONTEXT_VERSION,team_id="home",opponent_team_id="away",
               home_team_id="home",away_team_id="away")
    row["matchup_context"]=dict(event_id=row["event_id"],contract=row["contract"],
        team=team("home",[1,3],111),opponent=team("away",[3,6],116),
        position_defense=dict(source_sha256=SHA,as_of_utc=snap.isoformat(),
            person_id=row["person_id"],team_id="home",opponent_team_id="away",
            position="SG",contract=row["contract"],roster_position_reviewed=True,
            unit="stat_per_100_possessions",sample_games=12, opponent_allowed=24, league_allowed=20,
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
    return row


class UnifiedQualityTests(unittest.TestCase):
    def test_combined_market_fit_and_future_score(self):
        from challenger_nba_matchup_context import VERSION as CONTEXT_VERSION
        h=[contextual(row) for row in rows()]
        now=START+timedelta(days=321)
        report,model=train_market(h,"player_prop","rebounds_over",now,
            probability_quality=True,context_version=CONTEXT_VERSION)
        self.assertIsNotNone(model)
        self.assertEqual(model["context_version"],CONTEXT_VERSION)
        self.assertEqual(model["probability_quality_version"],VERSION)
        self.assertIn("ctx_team_back_to_back",model["fit"]["features"])
        self.assertIn("ctx_positional_allowed_ratio",model["count_bank"]["features"])
        self.assertIn("matched_holdout_without_context",report)
        self.assertIn("untouched_holdout_calibration",report)
        self.assertGreater(report["untouched_holdout_count_distribution"]["eligible_holdout_rows"],0)
        candidate=rows(322)[-1]
        snap=now+timedelta(hours=1)
        candidate.update(event_id="future",snapshot_utc=snap.isoformat(),
            start_utc=(snap+timedelta(hours=1)).isoformat(),features_asof_utc=snap.isoformat(),
            availability_checked_at_utc=snap.isoformat(),availability_reviewed=True)
        candidate=with_position_lineup(quote(contextual(candidate)))
        score=score_future_market(model,candidate,snap+timedelta(minutes=1))
        self.assertEqual(score["status"],"HOLD")
        self.assertEqual(score["context_version"],CONTEXT_VERSION)
        self.assertEqual(score["calibration"],VERSION)
        self.assertFalse(score["certified_prediction"])
        self.assertEqual(score["wager_stake"],0)
        self.assertIsNotNone(score["count_distribution_research_only"])
        self.assertAlmostEqual(score["fair_market_probability"],.5)
        for key in ("matchup_context","context_version"):
            bad=copy.deepcopy(candidate)
            del bad[key]
            with self.assertRaises(ValueError):
                score_future_market(model,bad,snap+timedelta(minutes=1))
        bad=copy.deepcopy(candidate)
        bad["features"]["money_pct"]=90
        with self.assertRaises(ValueError):
            score_future_market(model,bad,snap+timedelta(minutes=1))

    def test_combined_moneyline_fit_and_future_score(self):
        from challenger_nba_probability import train_engine,score_future_event
        from challenger_nba_matchup_context import VERSION as CONTEXT_VERSION
        def moneyline(row):
            row=contextual(row)
            row.update(market_type="moneyline",selection_type="home",
                features_asof_utc=row["snapshot_utc"],
                event_source_url="https://example.org/event",
                feature_source_url="https://example.org/features",
                outcome_source_url="https://example.org/result",
                qualified_for_challenger_backtest=True,
                features=dict(pregame_away_prior_margin_avg=1,
                    pregame_away_prior_win_rate=.5,pregame_home_prior_margin_avg=row["features"]["minutes"]-25,
                    pregame_home_prior_win_rate=.6))
            return row
        h=[moneyline(row) for row in rows()]
        now=START+timedelta(days=321)
        report,model=train_engine(h,now,probability_quality=True,context_version=CONTEXT_VERSION)
        self.assertIsNotNone(model)
        self.assertEqual(model["context_version"],CONTEXT_VERSION)
        self.assertEqual(model["probability_quality_version"],VERSION)
        self.assertIn("matched_holdout_without_context",report)
        self.assertIn("untouched_holdout_calibration",report)
        c=rows(322)[-1]
        snap=now+timedelta(hours=1)
        c.update(event_id="future-moneyline",snapshot_utc=snap.isoformat(),
            start_utc=(snap+timedelta(hours=1)).isoformat(),
            availability_checked_at_utc=snap.isoformat(),availability_reviewed=True,
            availability_source_url="https://example.org/availability")
        c=moneyline(c)
        score=score_future_event(model,c,snap+timedelta(minutes=1))
        self.assertEqual(score["context_version"],CONTEXT_VERSION)
        self.assertEqual(score["calibration"],VERSION)
        self.assertFalse(score["bet_ready"])
        self.assertFalse(score["certified_prediction"])
        self.assertEqual(score["wager_stake"],0)
        del c["context_version"]
        with self.assertRaises(ValueError):
            score_future_event(model,c,snap+timedelta(minutes=1))


if __name__=="__main__":
    unittest.main()
