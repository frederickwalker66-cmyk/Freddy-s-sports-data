"""Synthetic tests of market feature allowlist; no live forecasts or training evidence."""
from datetime import datetime, timezone
import unittest
from v8_nba_training_intake import market_feature_review
from challenger_market_probability import train_market

NOW = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)

def row(market="spread", prospective=False):
    features = {
        "spread": {"pregame_margin": 3, "rest": 1, "availability": 1},
        "total": {"pace": 100, "offensive_efficiency": 110,
                  "defensive_efficiency": 108, "scoring_variance": 20},
        "player_prop": {"minutes": 25, "usage": 20, "last_5": 15,
                        "last_10": 14, "opponent_defense": 110, "availability": 1},
        "player_combo": {"minutes": 25, "usage": 20,
                         "component_distributions": [10, 5],
                         "covariance": [[4, 1], [1, 3]]},
    }[market]
    return {"league": "nba", "market": market, "contract": "synthetic",
            "event_id": "synthetic-event", "snapshot_utc": "2026-12-11T11:00:00Z" if prospective else "2026-12-09T11:00:00Z",
            "start_utc": "2026-12-11T14:00:00Z" if prospective else "2026-12-09T14:00:00Z",
            "outcome_verified_at_utc": "2026-12-09T17:00:00Z",
            "postgame_ticket": False, "features": features, "line": 3.5,
            "outcome": 1, "independent_asof_review": True,
            "independent_outcome_review": True,
            "feature_snapshot_sha256": "a"*64, "outcome_snapshot_sha256": "b"*64}

class MarketFeatureIsolationTests(unittest.TestCase):
    def test_allowed_game_and_prop_schemas_still_screen(self):
        for market in ("spread", "total", "player_prop"):
            with self.subTest(market=market):
                report = market_feature_review([row(market)], NOW)
                self.assertEqual(report["counts"].get(market+"_schema_screened"), 1)
                self.assertEqual(report["training_rows_released"], 0)

    def test_market_and_outcome_columns_rejected(self):
        for market in ("spread", "total", "player_prop", "player_combo"):
            for extra in ("money_pct", "ticket_pct", "sharp_edge", "american_odds",
                          "implied_probability", "final_score", "outcome",
                          "line", "unknown_column"):
                with self.subTest(market=market, extra=extra):
                    example = row(market)
                    example["features"][extra] = 1
                    report = market_feature_review([example], NOW)
                    self.assertEqual(report["counts"]["rejected"], 1)
                    self.assertNotIn(market+"_schema_screened", report["counts"])

    def test_prospective_unknown_feature_rejected(self):
        example = row(prospective=True)
        example["features"]["sharp_edge"] = 50
        report = market_feature_review([example], NOW, prospective=True)
        self.assertEqual(report["counts"]["rejected"], 1)

    def test_training_does_not_accept_injected_column(self):
        example = row()
        example["features"]["money_pct"] = 95
        report, artifact = train_market([example], "spread", "synthetic", now=NOW)
        self.assertEqual(report["review_attested_rows"], 0)
        self.assertIsNone(artifact)
        self.assertEqual(report["status"], "HOLD")

    def test_clean_row_reaches_review_only_count(self):
        report, artifact = train_market([row()], "spread", "synthetic", now=NOW)
        self.assertEqual(report["review_attested_rows"], 1)
        self.assertIsNone(artifact)
        self.assertEqual(report["certified_predictions"], 0)

if __name__ == "__main__":
    unittest.main()
