"""Synthetic probability-quality tests; no claims about real-world performance."""
from datetime import datetime, timedelta, timezone
import copy
import unittest

from challenger_probability_quality import (VERSION, implied, market_comparison,
    walk_forward, calibrate, count_bank, count_distribution)
from challenger_market_probability import train_market, score_future_market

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


if __name__=="__main__":
    unittest.main()
