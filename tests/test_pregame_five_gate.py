import unittest
from datetime import datetime, timedelta, timezone
from research.pregame_five_gate import run


class FiveGateTests(unittest.TestCase):
    def test_empty_slate(self):
        result = run({"sport": "nba", "selections": []},
                     now=datetime(2026, 11, 20, 22, 0, tzinfo=timezone.utc))
        self.assertEqual(result["counts"]["TAKE"], 0)

    def test_untrusted_claims_never_take(self):
        now = datetime(2026, 11, 20, 22, 0, tzinfo=timezone.utc)
        item = {"sport": "nba", "selection": "over",
                "injury_and_roster_evidence": {"verified": True},
                "quote": {"event_id": "e", "market": "points", "selection_id": "p",
                          "sportsbook": "DraftKings", "provider_record_id": "x",
                          "american_odds": -110, "observed_at": "2026-11-20T21:59:00Z",
                          "event_start_at": "2026-11-20T23:00:00Z",
                          "source_signature": "self-attested"},
                "forecast": {"event_id": "e", "market": "points", "selection_id": "p",
                             "model_id": "Champion-001", "model_probability": 0.7,
                             "predicted_at": "2026-11-20T21:59:00Z",
                             "forecast_run_id": "r", "model_artifact_sha256": "x",
                             "source_signature": "self-attested"}}
        result = run({"selections": [item]}, now=now)
        row = result["rows"][0]
        self.assertEqual(row["decision"], "HOLD")
        self.assertIsNone(row["verified_ev_percent"])
        self.assertIsNone(row["champion_001_probability_percent"])
        self.assertEqual(row["break_even_probability_percent"], 52.38)

    def test_phone_prop_requires_workload_even_with_json_assertions(self):
        snapshot = {"sport": "run_nba", "selections": [
            {"quote": {"market": "player_pr_over"}, "verified_player_forms": {"x": True}},
            {"quote": {"market": "moneyline"}},
        ]}
        prop, game = run(snapshot)["rows"]
        self.assertEqual(prop["workload_blockers"], ["missing_player_readiness_evidence"])
        self.assertEqual(prop["gates"]["2_roster_injury_starters"], "HOLD_NBA_WORKLOAD")
        self.assertEqual(game["workload_blockers"], [])
        self.assertEqual(prop["decision"], "HOLD")

    def test_invalid_snapshot(self):
        with self.assertRaises(ValueError):
            run({"selections": "not-a-list"})


class NFLTests(unittest.TestCase):
    def setUp(self):
        from tests import test_sharp_edge_certification as fixtures
        f = fixtures.SharpEdgeCertificationTests("test_missing_keys_holds")
        self.credentials = dict(model_key=f.MODEL_KEY, odds_key=f.ODDS_KEY,
                                release_key=f.RELEASE_KEY, approved_model_versions=(f.VERSION,))
        self.f = f
        self.candidate = f.candidate()
        self.model = self.candidate["model_attestation"]["payload"]
        self.price = self.candidate["odds_attestation"]["payload"]
        for record in (self.model, self.price):
            record.update(sport="nfl", market_id="player_rushing_attempts",
                          event_id="test-nfl", person_id="test-qb", side="under",
                          selection_id="qb-under", selection="QB under 8.5 carries", line=8.5)
        self.model.update(roster_injury_verified=True, roster_source_receipt_id="fixture")
        self.price["final_pregame_recheck"] = True
        # Fictional signed final-inactives/usage receipts. No real data.
        asof = datetime.fromisoformat(self.price["observed_at"])
        self.price["event_start"] = (asof + timedelta(minutes=60)).isoformat()
        self.model["nfl_roster_context"] = {
            "event_id": "test-nfl", "status_conflict": False,
            "final_inactive_list_confirmed": True, "both_team_rosters_reviewed": True,
            "verified_at": (asof - timedelta(minutes=3)).isoformat(),
            "official_active_list_sha256": "c" * 64,
            "official_active_list_url": "https://www.nfl.com/synthetic-test-only",
            "recalculated_team_usage_sha256": "d" * 64,
            "team_usage_recalculated_after_roster_review": True,
            "selected_player": {"person_id": "test-qb", "roster_status": "active",
                                "injury_status": "available",
                                "final_active_status": "confirmed_active"},
        }
        self.price["roster_rechecked_at"] = asof.isoformat()
        self.price["roster_active_list_sha256"] = "c" * 64
        self.quote = dict(sportsbook="DraftKings", market=self.price["market_id"],
                          event_id="test-nfl", selection_id="qb-under", side="under",
                          person_id="test-qb", line=8.5, american_odds=100,
                          observed_at=self.price["observed_at"], event_start_at=self.price["event_start"],
                          provider_record_id=self.price["checkout_receipt_id"])
        self.item = dict(selection=self.price["selection"], quote=self.quote,
                         signed_candidate=self.candidate)
        self.snapshot = {"sport": "nfl", "selections": [self.item]}

    def signed_review(self):
        self.candidate["model_attestation"] = self.f.signed(self.model, self.f.MODEL_KEY)
        self.candidate["odds_attestation"] = self.f.signed(self.price, self.f.ODDS_KEY)
        return run(self.snapshot, credentials=self.credentials)["rows"][0]

    def test_signed_exact_market_and_no_keys_from_json(self):
        row = self.signed_review()
        self.assertEqual((row["decision"], row["verified_ev_percent"]), ("TAKE", 20))
        self.snapshot["credentials"] = self.credentials
        self.assertEqual(run(self.snapshot)["counts"]["TAKE"], 0)
        self.model["probability"] = .30
        self.assertEqual(self.signed_review()["decision"], "PASS")

    def test_reject_changed_quote_player_or_display(self):
        for key, value in (("american_odds", -119), ("person_id", "another"),
                           ("side", "over"), ("line", 7.5), ("event_id", "wrong")):
            with self.subTest(key=key):
                original = self.quote[key]
                self.quote[key] = value
                self.assertEqual(self.signed_review()["decision"], "HOLD")
                self.quote[key] = original
        self.item["selection"] = "Different bet"
        self.assertEqual(self.signed_review()["decision"], "HOLD")

    def test_whole_spreads_require_non_push_basis(self):
        for record in (self.model, self.price, self.quote):
            record.update(line=-3, side="home")
        self.model["market_id"] = self.price["market_id"] = self.quote["market"] = "point_spread"
        self.assertEqual(self.signed_review()["decision"], "HOLD")
        self.model["probability_basis"] = "conditional_on_no_push"
        self.assertEqual(self.signed_review()["probability_basis"], "conditional_on_no_push")

    def test_unavailable_injured_reserve_and_unconfirmed_players_hold(self):
        player = self.model["nfl_roster_context"]["selected_player"]
        for field, value in (("roster_status", "injured_reserve"),
                             ("injury_status", "out"), ("injury_status", "questionable"),
                             ("final_active_status", "inactive")):
            old = player[field]
            player[field] = value
            row = self.signed_review()
            self.assertEqual(row["decision"], "HOLD")
            self.assertIn("NFL_SELECTED_PLAYER_NOT_CONFIRMED_ACTIVE", row["reason"])
            player[field] = old

    def test_roster_digest_change_or_missing_usage_holds(self):
        self.price["roster_active_list_sha256"] = "e" * 64
        self.assertIn("NFL_ROSTER_CHANGED_RECALCULATE_AND_REPRICE", self.signed_review()["reason"])
        self.price["roster_active_list_sha256"] = "c" * 64
        self.model["nfl_roster_context"]["team_usage_recalculated_after_roster_review"] = False
        self.assertEqual(self.signed_review()["decision"], "HOLD")

    def test_final_list_missing_stale_and_other_book_hold(self):
        context = self.model.pop("nfl_roster_context")
        self.assertEqual(self.signed_review()["decision"], "HOLD")
        self.model["nfl_roster_context"] = context
        old = context["verified_at"]
        context["verified_at"] = "2020-01-01T00:00:00Z"
        self.assertEqual(self.signed_review()["decision"], "HOLD")
        context["verified_at"] = old
        context["official_active_list_url"] = "https://nfl.com.example.org/untrusted"
        self.assertEqual(self.signed_review()["decision"], "HOLD")
        context["official_active_list_url"] = "https://www.nfl.com/synthetic-test-only"
        self.price["sportsbook"] = self.quote["sportsbook"] = "FanDuel"
        self.assertEqual(self.signed_review()["decision"], "HOLD")

    def test_roster_final_recheck_and_stale_price(self):
        self.model["roster_injury_verified"] = False
        self.assertEqual(self.signed_review()["decision"], "HOLD")
        self.model["roster_injury_verified"] = True
        self.price["final_pregame_recheck"] = False
        self.assertEqual(self.signed_review()["decision"], "HOLD")
        self.price["final_pregame_recheck"] = True
        self.price["observed_at"] = self.quote["observed_at"] = self.model["predicted_at"] = "2020-01-01T00:00:00Z"
        self.assertEqual(self.signed_review()["decision"], "HOLD")


class ResultAuditTests(unittest.TestCase):
    def setUp(self):
        def pick(event, team, side, line, market="point_spread", person=None):
            return {"selection": person or team, "quote": {
                "event_id": event, "event_start_at": "2025-01-01T01:00:00Z", "person_id": person,
                "team": team, "side": side, "line": line, "market": market}}
        def score(event, home, away, hs, vs):
            return dict(event_id=event, home=home, away=away, home_score=hs, away_score=vs,
                        source="test-score", status="final", observed_at="2025-01-01T05:00:00Z")
        self.score = score("B", "BUF", "CHI", 31, 28)
        self.box = dict(self.score, source="test-box", players={
            "qb": dict(team="BUF", played=True, rushing_attempts=8),
            "rb": dict(team="BUF", played=True, touchdowns_scored=0)})
        self.snapshot = {"sport": "nfl", "selections": [
            pick("A", "SEA", "away", -11.5), pick("B", "BUF", "home", -3),
            pick("B", "BUF", "yes", 0.5, "player_anytime_touchdown", "rb"),
            pick("B", "BUF", "under", 8.5, "player_rushing_attempts", "qb")],
            "nfl_results": {"A": {"score": score("A", "PHI", "SEA", 17, 25)},
                            "B": {"score": self.score, "box": self.box}}}

    def results(self):
        from research.nfl_result_audit import audit
        return [row["result"] for row in audit(self.snapshot)["rows"]]

    def test_live_or_lagged_never_graded(self):
        self.score["status"] = "live"
        self.assertEqual(self.results(), ["LOSS", "PENDING", "PENDING", "PENDING"])
        self.score["status"] = "final"
        self.box["status"] = "live"
        self.assertEqual(self.results(), ["LOSS", "PUSH", "PENDING", "PENDING"])
        self.box["status"] = "final"
        self.score["home_score"] = 34
        self.assertEqual(self.results(), ["LOSS", "WIN", "PENDING", "PENDING"])

    def test_final_and_missing_data(self):
        self.assertEqual(self.results(), ["LOSS", "PUSH", "LOSS", "WIN"])
        self.box["players"]["qb"]["rushing_attempts"] = 9
        del self.box["players"]["rb"]["touchdowns_scored"]
        self.assertEqual(self.results(), ["LOSS", "PUSH", "PENDING", "LOSS"])
        self.box["event_id"] = "wrong"
        self.assertEqual(self.results()[-1], "PENDING")
