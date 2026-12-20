"""Synthetic full-league positional aggregation tests; never real training evidence."""
import copy
import unittest
from datetime import datetime,timedelta,timezone
from challenger_nba_position_aggregation import aggregate,build_position_block
from challenger_nba_matchup_context import validate_position_rates

T=datetime(2024,1,1,20,tzinfo=timezone.utc)
SHA="a"*64
POSITIONS=("PG","SG","SF","PF","C")
TEAMS=[str(i) for i in range(30)]

def window():
    games=[]
    for round in range(5):
        for i in range(15):
            a,b=str(i),str(15+(i+round)%15)
            game_id=f"{round}-{i}"
            tip=T+timedelta(days=round)
            sides=[]
            for team in (a,b):
                players=[dict(person_id=f"{team}-{p}",position=p,
                    historical_assignment_reviewed=True,assignment_source_sha256=SHA,
                    pts=20+int(team)%3,reb=5,ast=4,tpm=2) for p in POSITIONS]
                sides.append(dict(team_id=team,actual_offensive_possessions=100,
                    box_source_sha256=SHA,players=players,
                    official_player_stat_totals={s:sum(p[s] for p in players) for s in ("pts","reb","ast","tpm")}))
            games.append(dict(event_id=game_id,start_utc=tip.isoformat(),
                final_observed_utc=(tip+timedelta(hours=3)).isoformat(),status="final",offenses=sides))
    return dict(window_start_utc=(T-timedelta(hours=1)).isoformat(),
        window_end_utc=(T+timedelta(days=5)).isoformat(),as_of_utc=(T+timedelta(days=5,hours=1)).isoformat(),
        reviewed_complete_game_manifest=True,reviewed_actual_possessions=True,historical_positions_reviewed=True,
        position_basis="historical_game_specific_single_position",fallback_position_assignments=0,
        manifest_source_sha256=SHA,assignment_source_sha256=SHA,possession_source_sha256=SHA,
        league_team_ids=list(TEAMS),expected_final_event_ids=[g["event_id"] for g in games],games=games)

def candidate():
    return dict(event_id="future",person_id="player",team_id="0",opponent_team_id="15",
        position="PF",position_stat="pra",contract="pra_over",roster_position_reviewed=True,
        target_position_basis="pregame_role_reviewed",snapshot_utc=(T+timedelta(days=5,hours=2)).isoformat())

class PositionAggregationTests(unittest.TestCase):
    def test_full_league_weighted_rate_and_combo(self):
        w=window()
        c=candidate()
        result=aggregate(w,c["snapshot_utc"])
        self.assertEqual(len(result["teams"]),30)
        self.assertEqual(result["league"]["PF"]["games"],150)
        self.assertFalse(result["independent_authentication"])
        p=build_position_block(w,c,"pra")
        a,b=validate_position_rates(p,datetime.fromisoformat(c["snapshot_utc"]))
        self.assertEqual(p["sample_games"],5)
        self.assertAlmostEqual(b,30)
        self.assertAlmostEqual(a,100*p["opponent_stat_total"]/p["opponent_offensive_possessions"])

    def test_profile_uses_distinct_position_buckets_and_same_stat(self):
        w,c=window(),candidate()
        # Give just one position a distinct allowance against opponent 15.
        first=w["games"][0]["offenses"][0]
        first["players"][0]["pts"]+=10
        first["official_player_stat_totals"]["pts"]+=10
        profile={}
        block=build_position_block(w,c,"pra",defense_profile=profile)
        rows={row["position"]:row for row in profile["rows"]}
        self.assertEqual(tuple(rows),POSITIONS)
        self.assertEqual(profile["stat"],"pra")
        self.assertEqual(profile["opponent_team_id"],"15")
        self.assertEqual(rows["PG"]["opponent_allowed_per_100"],
                         rows["PF"]["opponent_allowed_per_100"]+2)
        self.assertEqual(rows["PF"]["opponent_allowed_per_100"],block["opponent_allowed"])
        self.assertEqual(rows["SG"]["opponent_sample_games"],5)
        self.assertEqual(rows["C"]["opponent_possessions"],500)
        self.assertFalse(profile["probability_replaced"])

    def test_zero_baseline_is_reported_without_a_fake_ratio(self):
        w,c=window(),candidate()
        for game in w["games"]:
            for offense in game["offenses"]:
                offense["players"][0]["tpm"]=0
                offense["official_player_stat_totals"]["tpm"]-=2
        c.update(position_stat="threes",contract="threes_over")
        profile={}
        build_position_block(w,c,"threes",defense_profile=profile)
        self.assertEqual(profile["rows"][0]["position"],"PG")
        self.assertIsNone(profile["rows"][0]["allowed_vs_league_ratio"])
        self.assertEqual(profile["rows"][1]["allowed_vs_league_ratio"],1.0)

    def test_incomplete_or_unsafe_inputs_rejected(self):
        changes=[
            lambda w:w["games"].pop(),
            lambda w:w["league_team_ids"].pop(),
            lambda w:w.update(fallback_position_assignments=1),
            lambda w:w.update(reviewed_actual_possessions=False),
            lambda w:w["games"][0]["offenses"][0].update(actual_offensive_possessions=99.2),
            lambda w:w["games"][0]["offenses"][0]["players"][0].update(position="G"),
            lambda w:w["games"][0]["offenses"][0]["players"][0].update(pts=99),
            lambda w:w["games"][0]["offenses"][0]["players"][0].update(historical_assignment_reviewed=False),
            lambda w:w["games"][0].update(final_observed_utc="2025-01-01T00:00:00Z"),
            lambda w:w["games"][1].update(event_id=w["games"][0]["event_id"])]
        for edit in changes:
            w=window()
            edit(w)
            with self.assertRaises(ValueError):
                aggregate(w,candidate()["snapshot_utc"])

    def test_target_event_cannot_enter_history(self):
        c=candidate()
        c["event_id"]="0-0"
        with self.assertRaises(ValueError):
            build_position_block(window(),c,"pra")

if __name__=="__main__":
    unittest.main()
