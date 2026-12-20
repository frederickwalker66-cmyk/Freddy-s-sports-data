import unittest
from research.forward_market_comparison import compare


class Comparison(unittest.TestCase):
    def setUp(self):
        self.f = dict(model_version="v8-nba-elo-forward-research-v0-fixed-k20-ha60",
            grade_status="GRADED_ESPN_PUBLISHED_FINAL_RESEARCH_ONLY", espn_event_id="1",
            original_home_team="H", original_away_team="A", certified_prediction=False,
            original_tipoff_utc="2026-01-01T01:00Z", original_forecast_utc="2026-01-01T00:00Z",
            published_final_observed_utc="2026-01-03T02:00Z", home_score_published=110, away_score_published=100,
            home_won_published_final_research_only=1, original_model_home_win_probability=.6)
        self.p = dict(record_type="paired_aggregator_moneyline_market_baseline_research_only",
            source="sharpapi_rest", league="nba", sportsbook_labeled_by_aggregator="draftkings",
            certified_prediction=False, bet_ready=False, provider_main_line_flag_for_both=True,
            provider_event_id="x", home_team="H",away_team="A", observed_home_selection_text="H",
            observed_away_selection_text="A", home_odds_american=-110, away_odds_american=-110,
            event_start_utc="2026-01-01T01:00Z", observations_received_by_utc="2026-01-01T00:05Z",
            home_quote_updated_utc="2026-01-01T00:04Z", away_quote_updated_utc="2026-01-01T00:04Z")

    def test_ambiguous_or_bad_timing(self):
        for p in (dict(self.p,provider_event_id="other"),dict(self.p,home_odds_american=-140)):
            self.assertEqual(compare([self.f], [self.p,p])["games_matched"],0)
        for p in (dict(self.p,observations_received_by_utc=self.f["original_tipoff_utc"]),
                  dict(self.p,home_quote_updated_utc="2025-12-31T23:59Z"),
                  dict(self.p,provider_main_line_flag_for_both=False)):
            self.assertEqual(compare([self.f],[p])["games_matched"],0)
        self.assertIsNone(compare([self.f],[self.p])["elo"])

    def test_first_pair_only_and_same_sample(self):
        fs, ps = [], []
        for i in range(50):
            name=str(i)
            fs.append(dict(self.f,espn_event_id=name,original_home_team=name))
            p=dict(self.p,provider_event_id=name,home_team=name,observed_home_selection_text=name)
            ps.extend([dict(p,home_odds_american=-200,observations_received_by_utc="2026-01-01T00:06Z"),p,p])
        result=compare(fs,ps)
        self.assertEqual(result["games_matched"],50)
        self.assertEqual(result["elo"]["brier"],.16)
        self.assertEqual(result["market"]["brier"],.25)
        self.assertEqual(result["certified_bets"],0)
