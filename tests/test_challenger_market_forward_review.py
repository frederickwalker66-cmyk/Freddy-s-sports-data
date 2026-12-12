"""Synthetic tests of archive integrity and outcome grading, not model performance."""
from copy import deepcopy
from datetime import datetime, timezone
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from challenger_market_forward_review import capture, digest, grade, VERSION


class ForwardReviewTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 12, 4, tzinfo=timezone.utc)
        self.ident = dict(event_id="game", selection_id="sel", market="player_combo",
                          contract="pra_over", line=39.5, person_id="player", team_id="team")
        self.row = dict(version=VERSION, identity=self.ident, model_sha256="a"*64,
                        scored_at_utc="2026-12-11T23:55:00Z", start_utc="2026-12-12T00:00:00Z",
                        snapshot_utc="2026-12-11T23:54:00Z", odds_snapshot_utc="2026-12-11T23:50:00Z",
                        feature_snapshot_sha256="b"*64, odds_snapshot_sha256="c"*64,
                        american_odds=-110, sportsbook="DraftKings", research_probability=.6,
                        candidate_sha256="d"*64, wager_stake=0, bet_ready=False,
                        certified_prediction=False, qualified_for_training=False,
                        qualified_for_shadow_ledger=False, independently_authenticated=False,
                        champion_001_modified=False)
        self.row["record_sha256"] = digest(self.row)
        self.outcome = dict(forecast_sha256=self.row["record_sha256"], identity=self.ident,
                            independent_outcome_review=True, exact_settlement_reviewed=True,
                            outcome_sha256="e"*64, outcome_verified_at_utc="2026-12-12T03:00:00Z", result="win")

    def test_grade_research_only(self):
        out = grade([self.row], [self.outcome], now=self.now)
        self.assertEqual(out["counts"]["review_attested_graded"], 1)
        self.assertAlmostEqual(out["by_model_market"][0]["calibration"]["brier"], .16)
        self.assertAlmostEqual(out["by_model_market"][0]["unit_stake_hypothetical_roi"], 100/110)
        self.assertEqual(out["independently_graded_predictions"], 0)
        self.assertFalse(out["recalibration_executed"])
        self.assertFalse(out["bet_ready"])

    def test_conflicts_and_voids(self):
        conflict = dict(self.outcome, result="loss")
        out = grade([self.row], [self.outcome, conflict], now=self.now)
        self.assertEqual(out["counts"]["conflicting_outcomes"], 1)
        self.assertEqual(out["by_model_market"], [])
        out = grade([self.row], [dict(self.outcome, result="void")], now=self.now)
        self.assertEqual(out["counts"]["void_or_push"], 1)

    def test_tamper_and_unreviewed_result(self):
        row = dict(self.row, research_probability=.99)
        out = grade([row], [self.outcome], now=self.now)
        self.assertEqual(out["valid_forecasts"], 0)
        out = grade([self.row], [dict(self.outcome, exact_settlement_reviewed=False)], now=self.now)
        self.assertEqual(out["counts"]["ungraded"], 1)
        out = grade([self.row], [dict(self.outcome, outcome_verified_at_utc="2026-12-11T23:58:00Z")], now=self.now)
        self.assertEqual(out["counts"]["invalid_outcomes"], 1)

    def test_capture_calls_existing_scorer_and_never_overwrites(self):
        candidate = dict(self.ident, postgame_ticket=False, start_utc=self.row["start_utc"],
                         snapshot_utc=self.row["snapshot_utc"], odds_snapshot_utc=self.row["odds_snapshot_utc"],
                         feature_snapshot_sha256="b"*64, odds_snapshot_sha256="c"*64, american_odds=-110)
        score = dict(certified_prediction=False, bet_ready=False, champion_001_modified=False,
                     wager_stake=0, research_probability=.6, model_sha256="a"*64,
                     scored_at_utc=self.row["scored_at_utc"])
        with TemporaryDirectory() as root, patch("challenger_market_probability.score_future_market", return_value=score) as scorer:
            record = capture({}, candidate, root)
            self.assertFalse(record["qualified_for_training"])
            scorer.assert_called_once()
            with self.assertRaises(FileExistsError):
                capture({}, dict(candidate, selection_id="alias"), root)
            with self.assertRaises(ValueError):
                capture({}, dict(candidate, postgame_ticket=True), root)


    def test_clv_same_line_and_no_training(self):
        row = dict(self.row, unboosted_price_reviewed=True)
        del row["record_sha256"]
        row["record_sha256"] = digest(row)
        quote = dict(forecast_sha256=row["record_sha256"], identity=self.ident,
                     sportsbook="DraftKings", closing_quote_reviewed=True,
                     last_available_pregame_quote_reviewed=True, unboosted_price=True,
                     quote_sha256="f"*64, captured_at_utc="2026-12-11T23:59:00Z",
                     american_odds=-130)
        out = grade([row], [], now=self.now, closing_quotes=[quote])
        metric = out["closing_price_review"]["by_model_market"][0]
        self.assertAlmostEqual(metric["mean_decimal_price_clv"], (1+100/110)/(1+100/130)-1)
        self.assertEqual(metric["positive_clv_rate"], 1)
        self.assertEqual(out["weekly_recalibration_readiness"]["status"], "HOLD")
        self.assertEqual(out["weekly_recalibration_readiness"]["independently_graded_predictions"], 0)
        self.assertFalse(out["weekly_recalibration_readiness"]["forward_evaluation_used_for_fit"])
        for key, value in [("identity", dict(self.ident, line=40.5)),
                           ("captured_at_utc","2026-12-12T00:01:00Z"),
                           ("unboosted_price",False),
                           ("last_available_pregame_quote_reviewed",False)]:
            with self.subTest(key=key):
                bad = dict(quote, **{key:value})
                result = grade([row], [], now=self.now, closing_quotes=[bad])
                self.assertEqual(result["closing_price_review"]["by_model_market"], [])
        conflict = dict(quote, american_odds=-140)
        result = grade([row], [], now=self.now, closing_quotes=[quote, conflict])
        self.assertEqual(result["counts"]["conflicting_closing_quotes"], 1)
        self.assertEqual(result["closing_price_review"]["by_model_market"], [])


if __name__ == "__main__":
    unittest.main()
