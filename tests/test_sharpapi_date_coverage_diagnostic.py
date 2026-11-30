import unittest
from research.sharpapi_date_coverage_diagnostic import diagnose


class CoverageDiagnosticTests(unittest.TestCase):
    def test_different_game_dates_never_match(self):
        forecasts = [{"original_home_team": "Atlanta Hawks",
                      "original_away_team": "Los Angeles Lakers",
                      "original_tipoff_utc": "2026-11-10T00:00:00+00:00",
                      "original_forecast_utc": "2026-11-09T21:00:00+00:00"}]
        odds = [{"league": "nba", "home_team": "Atlanta Hawks",
                 "away_team": "Los Angeles Lakers",
                 "event_start_time": "2026-12-01T00:00:00Z",
                 "timestamp": "2026-11-30T13:38:34Z",
                 "market_type": "moneyline", "sportsbook": "draftkings",
                 "is_player_prop": False, "is_alternate_line": False}]
        report = diagnose(forecasts, odds)
        self.assertEqual(report["overlapping_game_dates_utc"], [])
        self.assertEqual(report["qualifying_moneyline_overlap_games"], 0)
        self.assertEqual(report["certified_bets"], 0)
        self.assertEqual(report["decision"], "HOLD")

    def test_exact_match_is_research_only(self):
        forecasts = [{"original_home_team": "Atlanta Hawks",
                      "original_away_team": "Los Angeles Lakers",
                      "original_tipoff_utc": "2026-11-10T00:00:00+00:00",
                      "original_forecast_utc": "2026-11-09T21:00:00+00:00"}]
        odds = [{"league": "nba", "home_team": "Atlanta Hawks",
                 "away_team": "Los Angeles Lakers",
                 "event_start_time": "2026-11-10T00:00:00Z",
                 "timestamp": "2026-11-09T22:00:00Z",
                 "market_type": "moneyline", "sportsbook": "draftkings"}]
        report = diagnose(forecasts, odds)
        self.assertEqual(report["qualifying_moneyline_overlap_games"], 1)
        self.assertEqual(report["verified_executable_prices"], 0)
        self.assertEqual(report["certified_bets"], 0)


if __name__ == "__main__":
    unittest.main()
