"""Offline tests of opt-in collection and scope preservation. No provider calls."""
import io
import json
import unittest
from unittest.mock import patch, MagicMock
from urllib.parse import urlparse, parse_qs
from importlib.util import spec_from_file_location, module_from_spec
from pathlib import Path
import sys
from collector import collect, get_page, main, normalize_quote, nba_scope_params
from challenger_audit import audit, validate
from test_collector import NOW, example
from test_challenger_audit import EVENTS, observation

class NBAScopeTests(unittest.TestCase):
    def test_documented_filter_request_and_zero_network_dry_run(self):
        buf = io.StringIO()
        with patch("sys.argv", ["collector.py", "--dry-run", "--leagues", "nba",
                                "--max-pages", "1", "--nba-full-game-only"]), \
             patch("collector.urlopen", side_effect=AssertionError("real network")), \
             patch("sys.stdout", buf):
            self.assertEqual(main(), 0)
        report = json.loads(buf.getvalue())
        self.assertEqual(report["network_calls"], 0)
        self.assertEqual(report["max_possible_provider_requests"], 2)
        self.assertEqual(report["request_filters"]["props"]["period"], "full_game")
        self.assertIn("player_points_rebounds_assists", report["request_filters"]["props"]["market"])
        self.assertEqual(report["request_filters"]["main"]["is_main_line"], "true")
    def test_actual_request_query_is_bounded(self):
        response = MagicMock()
        response.__enter__.return_value = io.StringIO('{"data":[]}')
        with patch("collector.urlopen", return_value=response) as urlopen:
            get_page("fixture", "nba", "props", max_429_retries=0, nba_full_game_only=True)
        query = parse_qs(urlparse(urlopen.call_args.args[0].full_url).query)
        self.assertEqual(query["period"], ["full_game"])
        self.assertEqual(query["market"], [nba_scope_params("props")["market"]])
        self.assertEqual(query["date_range"], ["today"])
        self.assertEqual(query["is_main_line"], ["true"])
        self.assertEqual(query["limit"], ["200"])
        urlopen.assert_called_once()
    def test_scope_refuses_extra_pages_and_other_leagues(self):
        for league, pages in [(("nba",), 2), (("nfl",), 1)]:
            with patch("collector.get_page", side_effect=AssertionError("real network")):
                with self.assertRaises(ValueError):
                    collect("test", league, pages, nba_full_game_only=True)
    def test_scope_rejects_period_mismatch_categorical_alt_and_suspension(self):
        good = example(is_main_line=True,is_alternate_line=False,is_player_prop=True,selection_type="over")
        rows = [good, dict(good,id="q1",market_segment="1st_quarter"),
                dict(good,id="race",market_type="first_basket"),
                dict(good,id="alt",is_main_line=False,is_alternate_line=True),
                dict(good,id="inactive",is_active=False),
                dict(good,id="yes",selection_type="yes")]
        pages = [{"data":[],"pagination":{"has_more":False}},
                 {"data":rows,"pagination":{"has_more":True,"next_cursor":"next"}}]
        with patch("collector.get_page",side_effect=pages) as api, patch("collector.now_utc",return_value=NOW), patch("collector.time.sleep"):
            accepted, summary, calls = collect("fixture",("nba",),1,nba_full_game_only=True)
        self.assertEqual(calls,2);self.assertEqual(len(accepted),1)
        self.assertEqual(sum(summary[1]["scope_rejections"].values()),5)
        self.assertTrue(summary[1]["truncated"])
        self.assertFalse(summary[1]["page_complete_under_provider_pagination"])
        self.assertEqual(accepted[0]["requested_market_period"],"full_game")
        self.assertIsNone(accepted[0]["model_probability"])
        self.assertFalse(accepted[0]["certified_prediction"])
        self.assertTrue(all(x.kwargs["max_429_retries"]==0 for x in api.call_args_list))
    def test_preserves_period_and_actual_price_change_time(self):
        row = normalize_quote(example(market_segment="1st_quarter", price_updated_at="2026-10-28T19:40:00Z",is_active=False), NOW)
        self.assertEqual(row["market_segment"], "1st_quarter")
        self.assertEqual(row["price_updated_at"], "2026-10-28T19:40:00Z")
        self.assertIs(row["is_active"],False)
    def test_audit_rejects_explicit_non_full_game_and_inactive(self):
        r=validate(observation(market_segment="1st_half",is_active=False),EVENTS)
        self.assertIn("unsupported_nba_game_period",r)
        self.assertIn("inactive_sportsbook_market",r)
    def test_diagnostic_counts_provider_flagged_but_unsupported_rows(self):
        rows=[observation(market_type="1st_quarter_player_points",is_player_prop=True),
              observation(market_type="first_basket",is_player_prop=True),
              observation(market_type="player_points",is_player_prop=True,market_segment="full_game")]
        staged, quarantined, report = audit(rows, EVENTS)
        self.assertEqual(report["provider_flagged_player_prop_observations"],3)
        self.assertEqual(report["nba_supported_full_game_prop_name_observations"],1)
        self.assertEqual(len(staged),0)
        self.assertEqual(len(quarantined),3)
        self.assertEqual(report["certified_challenger_predictions"],0)
    def test_dashboard_period_cannot_enter_full_game_bucket(self):
        d = Path(__file__).resolve().parents[1] / "sharp-edge-pro"
        sys.path.insert(0,str(d))
        try:
            spec=spec_from_file_location("nba_scope_dashboard",d/"run_nba.py")
            mod=module_from_spec(spec);spec.loader.exec_module(mod)
            self.assertEqual(mod.classify({"market_type":"player_points","market_segment":"1st_quarter","is_player_prop":True}),"other_player_props")
            self.assertEqual(mod.classify({"market_type":"player_points","market_segment":"full_game"}),"points")
        finally:
            sys.path.pop(0)

if __name__=="__main__":
    unittest.main()
