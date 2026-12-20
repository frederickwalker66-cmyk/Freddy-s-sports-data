"""Synthetic NBA venue/travel regression cases. Not training evidence."""
from copy import deepcopy
from datetime import timedelta
import unittest

from challenger_nba_probability import (
    BLOCKED, moneyline_context_features, score_future_event, train_engine,
)
from challenger_nba_travel_context import VERSION
from test_challenger_nba_probability import AS_OF, next_event, stamp, synthetic_game
from challenger_prospective_outcome_validation import instant


def site(event, home, away, snapshot, west=False, neutral=False):
    return {"event_id": event, "home_team_id": home, "away_team_id": away,
            "neutral_site": neutral, "venue_id": "west" if west else "east",
            "latitude": 34.05 if west else 40.75,
            "longitude": -118.24 if west else -73.99,
            "timezone": "America/Los_Angeles" if west else "America/New_York",
            "as_of_utc": stamp(snapshot), "source_sha256": "a" * 64}


def contextual(row):
    row = deepcopy(row)
    start, snap = instant(row["start_utc"]), instant(row["snapshot_utc"])
    event = row["event_id"]
    form = list(row["features"].values())
    row.update(context_version=VERSION, home_team_id="h", away_team_id="a",
               team_id="h", opponent_team_id="a",
               features={"pregame_home_prior_margin_avg": form[0],
                         "pregame_away_prior_margin_avg": form[1],
                         "pregame_home_prior_win_rate": form[0],
                         "pregame_away_prior_win_rate": form[1]})
    def team(t, days, west):
        games = []
        for d in days:
            key = f"{event}-{t}-{d}"
            prior = start - timedelta(days=d)
            games.append({
                "event_id": key, "team_id": t, "status": "final",
                "start_utc": stamp(prior),
                "final_observed_utc": stamp(prior + timedelta(hours=3)),
                "venue": site(key, "other", t, snap, west=west),
            })
        return {"as_of_utc": stamp(snap), "source_sha256": "a" * 64,
                "team_id": t, "coverage_start_utc": stamp(start-timedelta(days=14)),
                "schedule_complete": True, "prior_games": games,
                "defense_sample_games": 5, "defensive_rating_per_100": 110}
    row["matchup_context"] = {
        "event_id": event, "target_venue": site(event, "h", "a", snap),
        "team": team("h", (3, 1), True), "opponent": team("a", (5, 2), False),
    }
    return row


class TravelContextTests(unittest.TestCase):
    def test_context_counts_return_home_and_time_zone_crossing(self):
        res = moneyline_context_features(contextual(synthetic_game(5)))
        self.assertEqual(res["ctx_travel_home_eastward_offset_hours"], 3)
        self.assertGreater(res["ctx_travel_home_since_prior_venue_miles"], 2400)
        self.assertAlmostEqual(res["ctx_travel_away_since_prior_venue_miles"], 0)
        self.assertEqual(res["ctx_team_rest_days"], 0)
        self.assertEqual(res["ctx_opponent_rest_days"], 1)
        self.assertEqual(res["ctx_team_back_to_back"], 1)
        self.assertEqual(res["ctx_travel_home_prior_away_streak_14d"], 2)
        self.assertEqual(res["ctx_travel_away_prior_away_streak_14d"], 2)
        self.assertEqual(res["ctx_travel_home_returning_home"], 1)

    def test_neutral_target_does_not_count_as_home(self):
        row = contextual(synthetic_game(5))
        row["matchup_context"]["target_venue"]["neutral_site"] = True
        res = moneyline_context_features(row)
        self.assertEqual(res["ctx_travel_neutral_site"], 1)
        self.assertEqual(res["ctx_travel_home_returning_home"], 0)

    def test_neutral_prior_game_breaks_away_streak(self):
        row = contextual(synthetic_game(5))
        row["matchup_context"]["team"]["prior_games"][-1]["venue"]["neutral_site"] = True
        self.assertEqual(moneyline_context_features(row)["ctx_travel_home_prior_away_streak_14d"], 0)

    def test_missing_or_post_snapshot_evidence_not_assumed(self):
        for change in ("missing", "future", "wrong_event", "inconsistent"):
            row = contextual(synthetic_game(5))
            prior = row["matchup_context"]["team"]["prior_games"][-1]
            if change == "missing":
                prior.pop("venue")
            elif change == "wrong_event":
                prior["venue"]["event_id"] = "wrong"
            elif change == "future":
                prior["venue"]["as_of_utc"] = row["start_utc"]
            else:
                prior["venue"]["latitude"] = 40.0
            with self.subTest(change=change), self.assertRaises(ValueError):
                moneyline_context_features(row)
            report, model = train_engine([row], as_of=AS_OF, context_version=VERSION)
            self.assertIsNone(model)
            self.assertEqual(report["rows_review_attested_and_settled"], 0)
            self.assertEqual(report["result"], BLOCKED)

    def test_ablation_and_future_scoring_use_same_opt_in_context(self):
        rows = [contextual(synthetic_game(i)) for i in range(30)]
        report, model = train_engine(rows, as_of=AS_OF, min_train=20, min_test=5,
                                     context_version=VERSION)
        self.assertIsNotNone(model)
        comparison = report["matched_holdout_travel_ablation"]
        self.assertEqual(comparison["games"], report["chronological_holdout_games"])
        self.assertIn("log_loss", comparison["with_travel"])
        self.assertFalse(comparison["real_world_improvement_established"])
        # Score a fresh future fixture with snapshot < tip and recent prior finals.
        candidate = next_event(model)
        tip = instant(candidate["snapshot_utc"]) + timedelta(hours=3)
        candidate["start_utc"] = stamp(tip)
        candidate = contextual(candidate)
        result = score_future_event(model, candidate, now=instant(candidate["snapshot_utc"]))
        self.assertTrue(0 < result["research_probability_home_win"] < 1)
        candidate["matchup_context"].pop("target_venue")
        with self.assertRaises(ValueError):
            score_future_event(model, candidate, now=instant(candidate["snapshot_utc"]))


if __name__ == "__main__":
    unittest.main()
