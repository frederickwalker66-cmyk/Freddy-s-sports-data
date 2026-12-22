"""Synthetic fixture tests only; never access API or spend credits."""
import copy
import unittest
from scripts.dunkapi_nba_history import candidate, timestamp, pregame_reference, inspect_day

def fixture():
    return {
        "game_id": "synthetic-1", "status": "final", "season_type": "regular",
        "starts_at": "2026-11-03T01:00:00Z",
        "home": {"score": 110}, "away": {"score": 105},
        "books": [{"provider": "DraftKings", "captured_at": "2026-11-03T00:55:00Z",
                   "home_ml_close": -125, "away_ml_close": 105,
                   "home_spread_close": -1.5, "spread_home_odds": -110,
                   "spread_away_odds": -110, "total_close": 220.5,
                   "over_odds": -110, "under_odds": -110}]
    }

class DunkAPITest(unittest.TestCase):
    def test_valid_candidate_not_certified(self):
        self.assertEqual(candidate(fixture())["qualification"], "candidate_only_independent_review_required")

    def test_invalid_capture_times(self):
        for value in (None, "2026-11-03T01:00:00Z", "2026-11-03T01:01:00Z", "2026-11-03T00:55:00", "bad"):
            with self.subTest(value=value):
                g = fixture()
                g["books"][0]["captured_at"] = value
                self.assertIsNone(candidate(g))

    def test_missing_or_invalid_prices(self):
        for key, value in (("home_ml_close", None), ("away_ml_close", 99), ("total_close", 0), ("over_odds", float("nan")), ("spread_home_odds", True)):
            with self.subTest(key=key):
                g = fixture()
                g["books"][0][key] = value
                self.assertIsNone(candidate(g))

    def test_non_draftkings(self):
        g = fixture()
        g["books"][0]["provider"] = "Other"
        self.assertIsNone(candidate(g))

    def test_duplicate_book(self):
        g = fixture()
        g["books"].append(copy.deepcopy(g["books"][0]))
        self.assertIsNone(candidate(g))

    def test_nonfinal_or_nonregular(self):
        for key, value in (("status", "scheduled"), ("season_type", "preseason")):
            g = fixture()
            g[key] = value
            self.assertIsNone(candidate(g))

    def test_ties_and_invalid_scores(self):
        for score in (110, -1, None, True):
            g = fixture()
            g["away"]["score"] = score
            self.assertIsNone(candidate(g))

    def test_timezone_equivalence(self):
        self.assertEqual(timestamp("2026-11-03T01:00:00Z"), timestamp("2026-11-02T20:00:00-05:00"))


def scheduled_fixture():
    game = fixture()
    game.update(status="scheduled", date="2026-11-02")
    game["home"] = {"team_id": "13", "abbrev": "LAL", "score": None}
    game["away"] = {"team_id": "9", "abbrev": "GS", "score": None}
    game["books"][0]["home_close_prob"] = 0.555
    game["books"][0]["away_close_prob"] = 0.488
    return game


class PregameReferenceTest(unittest.TestCase):
    at = "2026-11-03T00:58:00Z"
    day = "2026-11-02"

    def test_reference_does_not_copy_provider_probabilities(self):
        row = pregame_reference(scheduled_fixture(), self.at)
        self.assertIsNotNone(row)
        self.assertEqual(row["qualification"], "reference_only")
        self.assertIsNone(row["model_probability"])
        self.assertFalse(row["checkout_verified"])
        self.assertFalse(row["training_qualified"])
        self.assertEqual(row["shadow_stake"], 0)
        self.assertNotIn("home_close_prob", row["market"])
        self.assertNotIn("score", row["home"])

    def test_rejects_future_stale_missing_or_naive_capture(self):
        for capture in (None, "2026-11-03T00:59:00Z", "2026-11-02T22:57:00Z",
                        "2026-11-03T00:55:00", "2026-11-03T01:00:00Z"):
            with self.subTest(capture=capture):
                game = scheduled_fixture()
                game["books"][0]["captured_at"] = capture
                self.assertIsNone(pregame_reference(game, self.at))

    def test_rejects_started_or_final(self):
        self.assertIsNone(pregame_reference(scheduled_fixture(), "2026-11-03T01:00:00Z"))
        game = scheduled_fixture()
        game["status"] = "final"
        self.assertIsNone(pregame_reference(game, self.at))

    def test_rejects_identity_errors(self):
        for field in ("team_id", "abbrev"):
            game = scheduled_fixture()
            game["home"][field] = game["away"][field]
            self.assertIsNone(pregame_reference(game, self.at))
        game = scheduled_fixture()
        game["date"] = "2026-11-03"
        self.assertIsNone(pregame_reference(game, self.at))

    def test_rejects_non_dk_or_duplicate_books(self):
        game = scheduled_fixture()
        game["books"].append(copy.deepcopy(game["books"][0]))
        self.assertIsNone(pregame_reference(game, self.at))
        game = scheduled_fixture()
        game["books"][0]["provider"] = "Other"
        self.assertIsNone(pregame_reference(game, self.at))

    def test_batch_deduplicates_and_rejects_conflicts(self):
        game = scheduled_fixture()
        payload = {"data": {"games": [game, copy.deepcopy(game)]}}
        rows, report = inspect_day(payload, self.day, self.at, "pregame")
        self.assertEqual(len(rows), 1)
        self.assertEqual(report["certified_predictions"], 0)
        self.assertEqual(report["independently_qualified"], 0)
        other = copy.deepcopy(game)
        other["books"][0]["away_ml_close"] = 115
        payload["data"]["games"].append(other)
        rows, report = inspect_day(payload, self.day, self.at, "pregame")
        self.assertEqual(rows, [])
        self.assertEqual(report["conflicts_excluded"], 1)

    def test_invalid_duplicate_and_pagination_fail_closed(self):
        game = scheduled_fixture()
        other = copy.deepcopy(game)
        other["books"][0]["captured_at"] = None
        self.assertEqual(inspect_day({"data": {"games": [game, other]}}, self.day, self.at, "pregame")[0], [])
        with self.assertRaises(ValueError):
            inspect_day({"data": {"games": [game], "next_offset": 1}}, self.day, self.at, "pregame")

    def test_historical_mode_is_not_training(self):
        game = fixture()
        game["date"] = self.day
        rows, report = inspect_day({"data": {"games": [game]}}, self.day, self.at, "historical")
        self.assertEqual(len(rows), 1)
        self.assertFalse(report["training_executed"])
        self.assertEqual(report["independently_qualified"], 0)

if __name__ == "__main__":
    unittest.main()
