"""Synthetic NBA box score corroboration: no postgame stats become pregame features."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from unittest.mock import patch, MagicMock
import unittest

from challenger_nba_player_two_source_review import (
    GAMEBOOK_COLUMNS, SCHEMA, canonical, choose_games, compare_one, main,
    parse_nba_gamebook_text, run, fetch_public_boxscore_bytes,
)

NOW = datetime(2026, 11, 5, 13, tzinfo=timezone.utc)


def game_crosscheck(eid="401999001", nba_id="0022600001"):
    return {
        "crosscheck_status": "nba_second_source_final_score_agrees_research_only",
        "espn_research_event_id": eid,
        "official_nba_game_id": nba_id,
        "official_nba_start_utc": "2026-11-02T23:00:00Z",
        "source_checked_at_utc": "2026-11-04T12:00:00Z",
        "home_team": "Boston Celtics", "away_team": "New York Knicks",
        "official_nba_score": {"home": 111, "away": 100},
        "espn_published_score": {"home": 111, "away": 100},
        "training_row_qualified": False, "independent_feature_asof_verified": False,
        "independent_source_receipt_authenticated": False,
        "independent_bookmaker_settlement_verified": False,
        "certified_prediction": False, "bet_ready": False,
        "champion_001_modified": False,
    }


def espn_source(eid="401999001", points=28, home_dnp=False, swap_team=False, name="Jayson Tatum"):
    home_id, away_id = "2", "18"
    competitors = [
        {"homeAway": "home", "score": "111", "team": {"id": home_id,
                                     "displayName": "Boston Celtics"}},
        {"homeAway": "away", "score": "100", "team": {"id": away_id,
                                     "displayName": "New York Knicks"}},
    ]
    if swap_team:
        competitors[0]["team"]["displayName"] = "New York Knicks"
    def player(pid, player_name, dnp, vals):
        return {"athlete": {"id": pid, "displayName": player_name},
                "didNotPlay": dnp, "starter": not dnp, "stats": vals}
    def group(team, athlete):
        return {"team": {"id": team},
                "statistics": [{"names": ["MIN", "PTS", "REB", "AST", "STL", "BLK"],
                                "athletes": [athlete]}]}
    home_vals = [] if home_dnp else ["31:30", str(points), "7", "5", "2", "1"]
    return json.dumps({
        "header": {"id": eid, "competitions": [
            {"id": eid, "date": "2026-11-02T23:00:00Z", "status": {"type": {"completed": True}},
             "competitors": competitors}]},
        "boxscore": {"players": [
            group(home_id, player("100", name, home_dnp, home_vals)),
            group(away_id, player("200", "Jalen Brunson", False,
                                  ["32:00", "21", "3", "9", "1", "0"]))]}
    }).encode()


def nba_source(gameid="0022600001", points=28, home_played=True,
               duplicate=False, home_team="Celtics", name="Jayson Tatum"):
    def stats(p, r, a, s, b):
        return {"points": p, "reboundsTotal": r, "assists": a, "steals": s, "blocks": b}
    home = {"personId": 800, "name": name,
            "played": "1" if home_played else "0",
            "statistics": stats(points, 7, 5, 2, 1) if home_played else {}}
    return json.dumps({"game": {
        "gameId": gameid, "gameStatus": 3,
        "homeTeam": {"teamId": 1610612738, "teamCity": "Boston",
                     "teamName": home_team, "score": 111,
                     "players": [home, deepcopy(home)] if duplicate else [home]},
        "awayTeam": {"teamId": 1610612752, "teamCity": "New York",
                     "teamName": "Knicks", "score": 100,
                     "players": [{"personId": 900, "name": "Jalen Brunson",
                                  "played": "1", "statistics": stats(21, 3, 9, 1, 0)}]}}
    }).encode()


class TwoSourceNBAPlayerTests(unittest.TestCase):
    def test_exact_player_game_and_stats_agree_but_not_certified(self):
        e, o, c=espn_source(), nba_source(), game_crosscheck()
        rows=compare_one(c,e,o,NOW)
        self.assertEqual(len(rows),2)
        self.assertTrue(all(x["crosscheck_status"]=="two_source_player_stats_agree_research_only"
                            for x in rows))
        self.assertEqual(rows[0]["nba_official_person_id"],"800")
        self.assertTrue(all(x["stat_agreement"]["points"] for x in rows))
        self.assertEqual(rows[0]["record_type"],SCHEMA)
        self.assertFalse(rows[0]["independent_pregame_player_availability_verified"])
        self.assertFalse(rows[0]["qualified_for_player_prop_training"])
        self.assertIsNone(rows[0]["model_player_prop_probability"])

    def test_preserves_matched_minutes_threes_and_source_digests(self):
        e, n = json.loads(espn_source()), json.loads(nba_source())
        home = e["boxscore"]["players"][0]["statistics"][0]
        home["names"].append("3PT")
        home["athletes"][0]["stats"].append("3-7")
        n["game"]["homeTeam"]["players"][0]["statistics"].update(
            minutes="PT31M30.00S", threePointersMade=3)
        eb, nb = json.dumps(e).encode(), json.dumps(n).encode()
        row = compare_one(game_crosscheck(), eb, nb, NOW)[0]
        self.assertEqual(row["corroborated_stats_research_only"]["minutes"],31.5)
        self.assertEqual(row["corroborated_stats_research_only"]["threes_made"],3)
        self.assertEqual(row["espn_team_id"],"2")
        self.assertEqual(row["source_pair_sha256"]["nba"],hashlib.sha256(nb).hexdigest())
        self.assertEqual(row["two_source_observed_at_utc"],NOW.isoformat())

    def test_archived_gamebook_can_backfill_when_nba_json_fails(self):
        header = (
            "NATIONAL BASKETBALL ASSOCIATION    OFFICIAL SCORER'S REPORT\n"
            "FINAL BOX\nMonday, November 2, 2026 Boston\n"
        )
        def section(label, team, name, featured, others, rebounds, assists, steals, blocks):
            names = [name, "First Other", "Second Other", "Third Other", "Fourth Other"]
            rows = []
            for i, (player, pts) in enumerate(zip(names, [featured]+others)):
                fg, ft = divmod(pts, 2)
                reb, ast, stl, blk = (rebounds, assists, steals, blocks) if i == 0 else (0, 0, 0, 0)
                clock = "31:30" if i == 0 else "20:00"
                rows.append(f"{i:02} {player}   F   {clock} {fg} {fg} 0 0 {ft} {ft} "
                            f"0 {reb} {reb} {ast} 0 {stl} 0 {blk} 0 {pts}")
            return f"{label}: {team} (1-1)\n{GAMEBOOK_COLUMNS}\n" + "\n".join(rows) + "\n"
        box = header+section("VISITOR","New York Knicks","Jalen Brunson",21,[20,20,20,19],3,9,1,0)
        box += section("HOME","Boston Celtics","Jayson Tatum",28,[20,20,20,23],7,5,2,1)
        box += "SCORE BY PERIOD 1 2 3 4 FINAL\n"
        c = game_crosscheck()
        for bad in (box.replace("November 2,", "November 3,"),
                    box.replace("HOME: Boston Celtics", "HOME: Atlanta Hawks"),
                    box.replace("0 28", "0 27", 1),
                    box.replace(GAMEBOOK_COLUMNS, "MIN PTS")):
            with self.assertRaises(ValueError):
                parse_nba_gamebook_text(bad, c)

        def primary(url):
            if "summary?event=" in url:
                return espn_source()
            raise HTTPError(url, 403, "Forbidden", {}, None)
        def fallback(url):
            if url.endswith("_book.pdf"):
                return b"%PDF fixture"
            raise OSError("public page unavailable")
        with patch("challenger_nba_player_two_source_review.subprocess.run") as converter:
            converter.return_value.stdout = box.encode()
            rows, report, raws = run([c], primary, NOW, public_fetcher=fallback)
        self.assertEqual(report["games_compared_using_nba_gamebook"], 1)
        self.assertEqual(report["qualified_prop_training_observations"], 0)
        self.assertEqual(len(rows), 2)
        self.assertEqual(set(raws[c["espn_research_event_id"]]), {"espn", "nba_gamebook"})
        for row in rows:
            self.assertEqual(row["crosscheck_status"], "two_source_player_stats_agree_research_only")
            self.assertEqual(row["nba_boxscore_source"], "nba_gamebook")
            self.assertIsNone(row["nba_official_person_id"])
            self.assertEqual(row["source_pair_sha256"]["nba_gamebook"],
                             hashlib.sha256(b"%PDF fixture").hexdigest())
            self.assertFalse(row["qualified_for_player_prop_training"])

    def test_postgame_stat_disagreement_is_reported(self):
        rows=compare_one(game_crosscheck(),espn_source(points=29),nba_source(),NOW)
        self.assertEqual(rows[0]["crosscheck_status"],"two_source_player_stats_disagree")
        self.assertFalse(rows[0]["stat_agreement"]["points"])
        self.assertTrue(rows[0]["stat_agreement"]["rebounds"])

    def test_both_dnp_is_separate_from_zero_points_bet(self):
        rows=compare_one(game_crosscheck(),espn_source(home_dnp=True),
                         nba_source(home_played=False),NOW)
        self.assertEqual(rows[0]["crosscheck_status"],"two_source_dnp_agreement_research_only")
        self.assertIsNone(rows[0]["stat_agreement"])
        self.assertFalse(rows[0]["historical_bookmaker_prop_settlement_verified"])

    def test_dnp_vs_played_disagreement_must_not_create_prop_label(self):
        rows=compare_one(game_crosscheck(),espn_source(home_dnp=True),nba_source(),NOW)
        self.assertEqual(rows[0]["crosscheck_status"],"two_source_participation_disagreement")
        self.assertFalse(rows[0]["qualified_for_player_prop_training"])

    def test_exact_name_not_fuzzy_and_accents_normalize(self):
        self.assertEqual(canonical("Luka Dončić"),"luka doncic")
        rows=compare_one(game_crosscheck(),espn_source(name="Jayson S. Tatum"),
                         nba_source(),NOW)
        self.assertEqual(rows[0]["crosscheck_status"],
                         "no_exact_cross_provider_player_name_match")

    def test_official_game_id_mismatch_hard_rejected(self):
        with self.assertRaisesRegex(ValueError,"identity_or_final"):
            compare_one(game_crosscheck(),espn_source(),nba_source(gameid="0022600002"),NOW)

    def test_espn_game_score_and_clock_must_match_crosscheck(self):
        for field, value in (("score", "110"), ("score", None), ("date", "2026-11-03T23:00:00Z")):
            data = json.loads(espn_source())
            comp = data["header"]["competitions"][0]
            if field == "date":
                comp[field] = value
            else:
                comp["competitors"][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, "espn_boxscore_"):
                compare_one(game_crosscheck(), json.dumps(data).encode(), nba_source(), NOW)

    def test_wrong_game_score_rejected(self):
        o=json.loads(nba_source())
        o["game"]["homeTeam"]["score"]=110
        with self.assertRaisesRegex(ValueError,"score_mismatch"):
            compare_one(game_crosscheck(),espn_source(),json.dumps(o).encode(),NOW)

    def test_reversed_team_identity_rejected(self):
        with self.assertRaisesRegex(ValueError,"team_mismatch"):
            compare_one(game_crosscheck(),espn_source(),nba_source(home_team="Knicks"),NOW)

    def test_espn_team_identity_rejected(self):
        with self.assertRaisesRegex(ValueError,"mismatched_espn"):
            compare_one(game_crosscheck(),espn_source(swap_team=True),nba_source(),NOW)

    def test_duplicate_player_name_in_same_official_team_rejected(self):
        with self.assertRaisesRegex(ValueError,"duplicate_or_unknown_official"):
            compare_one(game_crosscheck(),espn_source(),nba_source(duplicate=True),NOW)

    def test_unqualified_game_cannot_trigger_network(self):
        cross=game_crosscheck()
        cross["training_row_qualified"]=True
        calls=[]
        with self.assertRaisesRegex(ValueError,"unqualified_or_invalid"):
            run([cross],fetcher=lambda url:calls.append(url),now=NOW)
        self.assertEqual(calls,[])

    def test_missing_second_source_fails_only_that_game(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            if "cdn.nba.com" in url:
                raise OSError("synthetic unavailable")
            return espn_source()
        rows,report,original=run([game_crosscheck()],fetcher=fetch,now=NOW)
        self.assertEqual(len(calls),2)
        self.assertEqual(rows,[])
        self.assertEqual(original,{})
        self.assertEqual(report["statuses"],{"blocked_OSError":1})
        self.assertEqual(report["qualified_prop_training_observations"],0)

    def test_partial_source_and_public_fallback_originals_remain_unparsed(self):
        calls, public_calls, archived = [], [], {}
        def fetch(url):
            calls.append(url)
            if "cdn.nba.com" in url:
                raise HTTPError(url,403,"blocked",{},None)
            return espn_source()
        def public(url):
            public_calls.append(url)
            if "espn.com" in url:
                raise HTTPError(url,404,"not found",{},None)
            if url.endswith("_book.pdf"):
                return b"%PDF-1.7 research fixture only"
            return b"<html>research fixture only</html>"
        rows,report,complete=run([game_crosscheck()],fetcher=fetch,now=NOW,
            source_archive=archived,public_fetcher=public)
        self.assertEqual(len(calls),2)
        self.assertEqual(len(public_calls),4)
        self.assertIn("https://www.nba.com/game/nyk-vs-bos-0022600001/box-score",public_calls)
        self.assertIn("https://www.basketusa.com/resultats/boxscore_021126_bos-nyk/",public_calls)
        self.assertIn("https://statsdmz.nba.com/pdfs/20261102/20261102_NYKBOS_book.pdf",public_calls)
        self.assertEqual(rows,[])
        self.assertEqual(complete,{})
        self.assertEqual(archived["401999001_espn.bin"],espn_source())
        self.assertEqual(archived["401999001_nba_public.bin"],b"<html>research fixture only</html>")
        self.assertEqual(archived["401999001_basketusa_public.bin"],b"<html>research fixture only</html>")
        self.assertEqual(archived["401999001_nba_gamebook.bin"],b"%PDF-1.7 research fixture only")
        obs=report["game_diagnostics"][0]["source_observations"]
        self.assertEqual(obs["nba"]["status"],"HTTP_403")
        self.assertEqual(obs["espn_public"]["status"],"HTTP_404")
        self.assertEqual(obs["espn"]["sha256"],hashlib.sha256(espn_source()).hexdigest())
        self.assertEqual(report["qualified_prop_training_observations"],0)
        self.assertEqual(report["certified_challenger_001_predictions"],0)

    def test_gamebook_retrieval_requires_exact_route_and_pdf_signature(self):
        url = "https://statsdmz.nba.com/pdfs/20261102/20261102_NYKBOS_book.pdf"
        with patch("challenger_nba_player_two_source_review.urlopen") as open_url:
            response = MagicMock()
            open_url.return_value.__enter__.return_value = response
            response.geturl.return_value = url
            response.read.return_value = b"%PDF-1.7 fixture"
            self.assertEqual(fetch_public_boxscore_bytes(url), b"%PDF-1.7 fixture")
            response.read.return_value = b"<html>not a PDF</html>"
            with self.assertRaisesRegex(ValueError, "non_pdf_gamebook_response"):
                fetch_public_boxscore_bytes(url)
            with self.assertRaisesRegex(ValueError, "untrusted_public_boxscore_url"):
                fetch_public_boxscore_bytes(url.replace("/20261102/", "/20261103/"))

    def test_primary_espn_failure_does_not_skip_other_publisher(self):
        calls, archived = [], {}
        def fetch(url):
            calls.append(url)
            if "espn.com" in url:
                raise HTTPError(url,429,"limited",{},None)
            return nba_source()
        rows,report,complete=run([game_crosscheck()],fetcher=fetch,now=NOW,
                                  source_archive=archived)
        self.assertEqual(len(calls),2)
        self.assertEqual(rows,[])
        self.assertEqual(complete,{})
        self.assertEqual(archived["401999001_nba.bin"],nba_source())
        self.assertEqual(report["game_diagnostics"][0]["source_observations"]["espn"]["status"],"HTTP_429")

    def test_successful_raw_archive_hashes_and_bounded_fetches(self):
        def fake(url):
            return nba_source() if "cdn.nba.com" in url else espn_source()
        rows,report,original=run([game_crosscheck()],fetcher=fake,now=NOW)
        self.assertEqual(len(rows),2)
        self.assertEqual(report["original_byte_hashes"]["401999001"]["nba"],
                         hashlib.sha256(nba_source()).hexdigest())
        self.assertEqual(original["401999001"]["espn"],espn_source())
        self.assertEqual(report["positive_ev_player_props"],0)
        self.assertFalse(report["champion_001_modified"])

    def test_workflow_routes_recovered_nba_ids_to_player_review(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / ".github/workflows/challenger-prospective-outcome-validation.yml").read_text()
        step = workflow.split("- name: Cross-check postgame NBA player boxscores",1)[1].split("- name:",1)[0]
        self.assertIn("--official-crosschecks prospective_validation/nba_original_daily_score_fallback_review.jsonl",step)
        self.assertNotIn("--official-crosschecks prospective_validation/nba_official_final_crosscheck.jsonl",step)
        primary = dict(game_crosscheck(),crosscheck_status="nba_official_source_unavailable")
        fallback = dict(game_crosscheck(),daily_score_fallback_used=True,
                        official_nba_source_url="https://www.nba.com/games?date=2026-11-02",
                        official_nba_original_html_sha256_self_attested="a"*64)
        self.assertEqual(choose_games([primary],NOW),[])
        self.assertEqual(choose_games([fallback],NOW),[fallback])
        player_rows, report, _ = run([fallback], now=NOW,
            fetcher=lambda url:nba_source() if "cdn.nba.com" in url else espn_source())
        self.assertEqual(len(player_rows),2)
        self.assertEqual(report["qualified_prop_training_observations"],0)
        self.assertTrue(all(row["qualified_for_player_prop_training"] is False
                            and row["bet_ready"] is False for row in player_rows))

    def test_duplicate_event_or_official_id_rejected(self):
        p1=game_crosscheck()
        p2=game_crosscheck(eid="401999002")
        with self.assertRaisesRegex(ValueError,"duplicate_or_conflicting"):
            choose_games([p1,p2],NOW)

    def test_cli_empty_game_crosschecks_is_valid_research_only(self):
        with TemporaryDirectory() as temp:
            f=Path(temp)/"crosschecks.jsonl"
            f.write_text("")
            self.assertEqual(main(["--official-crosschecks",str(f),
                                   "--output-dir",str(Path(temp)/"out")]),0)
            files=sorted(p.name for p in (Path(temp)/"out").iterdir())
            self.assertEqual(files,["nba_player_two_source_report.json",
                                    "nba_player_two_source_review.jsonl"])
            report=json.loads((Path(temp)/"out"/files[0]).read_text())
            self.assertEqual(report["games_checked"],0)
            self.assertEqual(report["certified_champion_001_predictions"],0)


if __name__=="__main__":
    unittest.main()
