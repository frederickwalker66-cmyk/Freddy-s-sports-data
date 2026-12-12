"""Synthetic regression of numerical contamination barriers; no provider calls."""
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

from challenger_sportsdataio_ingestion_trust import reject_untrusted_quantitative_evidence
from v8_nba_training_intake import market_feature_review
from challenger_market_probability import train_market
from challenger_joint_parlay_review import review_ticket_quote

NOW = datetime(2026,12,12,10,tzinfo=timezone.utc)


class QuantitativeEvidenceGateTests(unittest.TestCase):
    def test_nested_markers_and_provider_aliases(self):
        for row in (
            {"provider_payload":{"PlayerGameStats":[{"LastPlay":" SCRAMBLED "}] }},
            {"odds":{"source_url":"https://api.sportsdata.io/v3/nba"}},
            {"features_source":{"provider":"SportsDataIO"}},
            {"feature_provider":"Sports Data IO"},
            {"outcome_source_id":"sportsdataio_nba"},
            {"source_quality":"provider_numeric_data_unverified_may_be_scrambled"},
            {"numeric_values_eligible_for_training":False},
            {"nested":{"is_scrambled":True}},
        ):
            with self.subTest(row=row), self.assertRaisesRegex(ValueError,"quarantined"):
                reject_untrusted_quantitative_evidence(row)

    def test_unrelated_source_is_not_certified_by_screen(self):
        self.assertIsNone(reject_untrusted_quantitative_evidence(
            {"feature_provider":"nba","odds_provider":"DraftKings","features":{"minutes":30}}))

    def test_market_schema_and_fitter_exclude_marked_data(self):
        policy=json.loads(Path(__file__).resolve().parents[1].joinpath(
            "challenger_market_learning_policy.json").read_text())
        for market, keys in policy["markets"].items():
            if market not in ("spread","total","player_prop","player_combo"):
                continue
            features={key:1 for key in keys}
            if market=="player_combo":
                features.update(component_distributions=[20,8,5],covariance=[[1,0,0],[0,1,0],[0,0,1]])
            row=dict(league="nba",market=market,contract="example",features=features,
                     event_id="fixture",snapshot_utc="2026-12-10T20:00:00Z",
                     start_utc="2026-12-10T23:00:00Z",postgame_ticket=False,
                     line=20.5,outcome=1,outcome_verified_at_utc="2026-12-11T03:00:00Z",
                     independent_asof_review=True,independent_outcome_review=True,
                     feature_snapshot_sha256="a"*64,outcome_snapshot_sha256="b"*64,
                     feature_provider="SportsDataIO")
            self.assertEqual(market_feature_review([row],NOW)["counts"]["rejected"],1)
            report, artifact=train_market([row],market,"example",now=NOW)
            self.assertEqual(report["review_attested_rows"],0)
            self.assertIsNone(artifact)

    def test_marked_combined_price_blocked(self):
        q={"sportsbook":"DraftKings","odds_provider":"sportsdataio"}
        result=review_ticket_quote(q,["a","b"],"event",NOW)
        self.assertEqual(result["blocker"],"untrusted_quantitative_quote")
        self.assertIsNone(result["break_even"])


if __name__=="__main__":
    unittest.main()
