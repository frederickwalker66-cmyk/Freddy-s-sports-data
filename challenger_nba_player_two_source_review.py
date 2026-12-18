"""NBA league-operated versus ESPN historical player boxscore research comparison.

Consumes ONLY previously quarantined NBA official-final game identity receipts.
Comparing retrospective boxscores does NOT establish player availability before
tipoff, bookmaker prop grading, independently timestamped features, or a bet.
No automatic training, forecasts, Champion modification, or sportsbook calls.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import unicodedata
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

from challenger_nba_player_boxes import parse_summary, SUMMARY_BASE
from challenger_nba_official_final_crosscheck import RESEARCH_STATUS
from challenger_nba_schedule_clock import nba_team_name
from challenger_prospective_outcome_validation import instant

NBA_BOX_URL = "https://cdn.nba.com/static/json/liveData/boxscore/boxscore_{}.json"
MAX_GAMES = 3
MAX_BYTES = 4_000_000
MARKETS = ("points", "rebounds", "assists", "steals", "blocks")
SCHEMA = "challenger_nba_player_two_publisher_research_review_only"


def canonical(value):
    if not isinstance(value, str):
        return ""
    base = unicodedata.normalize("NFKD", value)
    clean = "".join(c for c in base if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", clean.casefold()).split())


def official_url(game_id):
    if not isinstance(game_id, str) or not re.fullmatch(r"\d{10}", game_id):
        raise ValueError("invalid_nba_official_box_game_id")
    return NBA_BOX_URL.format(game_id)


def fetch_json_bytes(url):
    if (not isinstance(url, str) or
            not (url.startswith("https://cdn.nba.com/static/json/liveData/boxscore/boxscore_")
                 and url == official_url(url.rsplit("_", 1)[-1].replace(".json", ""))
                 or url.startswith(SUMMARY_BASE) and url[len(SUMMARY_BASE):].isdigit())):
        raise ValueError("untrusted_nba_player_source_url")
    req = Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "FreddysPicksPlayerResearch/1.0",
    })
    with urlopen(req, timeout=18) as response:
        raw = response.read(MAX_BYTES+1)
    if len(raw) > MAX_BYTES:
        raise ValueError("source_exceeds_nba_boxscore_byte_limit")
    return raw


def validate_crosscheck(row, observed):
    if (not isinstance(row, dict)
            or row.get("crosscheck_status") != RESEARCH_STATUS
            or row.get("training_row_qualified") is not False
            or row.get("independent_feature_asof_verified") is not False
            or row.get("independent_source_receipt_authenticated") is not False
            or row.get("independent_bookmaker_settlement_verified") is not False
            or row.get("certified_prediction") is not False
            or row.get("bet_ready") is not False
            or row.get("champion_001_modified") is not False):
        raise ValueError("unqualified_or_invalid_nba_game_crosscheck")
    nba_id = row.get("official_nba_game_id")
    official_url(nba_id)
    eid = row.get("espn_research_event_id")
    if not isinstance(eid, str) or not eid.isdigit():
        raise ValueError("invalid_espn_game_identity")
    name_home, name_away = nba_team_name(row.get("home_team")), nba_team_name(row.get("away_team"))
    if not name_home or not name_away or name_home == name_away:
        raise ValueError("ambiguous_nba_game_teams")
    score = row.get("official_nba_score")
    if (not isinstance(score, dict) or type(score.get("home")) is not int
            or type(score.get("away")) is not int
            or not 0 <= score["home"] <= 250 or not 0 <= score["away"] <= 250
            or score["home"] == score["away"]
            or score != row.get("espn_published_score")):
        raise ValueError("nba_official_score_not_confirmed")
    checked_at = instant(row.get("source_checked_at_utc"))
    if checked_at > observed:
        raise ValueError("future_nba_game_source_check")
    return nba_id, eid, name_home, name_away


def choose_games(rows, observed, limit=MAX_GAMES):
    if (not isinstance(rows, list) or type(limit) is not int or not 1 <= limit <= MAX_GAMES
            or not isinstance(observed, datetime) or observed.tzinfo is None):
        raise ValueError("invalid_nba_player_review_plan")
    seen_e, seen_o, chosen = set(), set(), []
    for row in rows:
        if not isinstance(row, dict) or row.get("crosscheck_status") != RESEARCH_STATUS:
            continue
        nba, eid, _, _ = validate_crosscheck(row, observed)
        if nba in seen_o or eid in seen_e:
            raise ValueError("duplicate_or_conflicting_nba_game_id_crosswalk")
        seen_o.add(nba)
        seen_e.add(eid)
        chosen.append(row)
    return sorted(chosen, key=lambda x: (x["official_nba_start_utc"], x["official_nba_game_id"]),
                  reverse=True)[:limit]


def decode_source(raw):
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_BYTES:
        raise ValueError("invalid_nba_original_bytes")
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError("invalid_nba_json_source")
    return obj


def _played(value):
    if value in ("1", 1, True):
        return True
    if value in ("0", 0, False):
        return False
    raise ValueError("nba_official_played_status_missing")


def parse_nba_official(payload, crosscheck):
    """Check the exact official game, score, team identities and player statuses."""
    if not isinstance(payload, dict) or not isinstance(payload.get("game"), dict):
        raise ValueError("nba_official_boxscore_missing_game")
    g = payload["game"]
    if (str(g.get("gameId")) != crosscheck["official_nba_game_id"]
            or g.get("gameStatus") not in (3, "3")):
        raise ValueError("nba_game_identity_or_final_status_invalid")
    result, ids = {}, set()
    for side in ("home", "away"):
        team = g.get(side+"Team")
        if not isinstance(team, dict):
            raise ValueError("nba_official_team_missing")
        team_name = nba_team_name(str(team.get("teamCity", "")) + " " +
                                  str(team.get("teamName", "")))
        if team_name != nba_team_name(crosscheck[side+"_team"]):
            raise ValueError("official_nba_team_mismatch")
        if team.get("score") != crosscheck["official_nba_score"][side]:
            raise ValueError("nba_official_boxscore_score_mismatch")
        team_id = team.get("teamId")
        if type(team_id) not in (str, int) or not str(team_id).isdigit() or str(team_id) in ids:
            raise ValueError("invalid_official_nba_team_id")
        ids.add(str(team_id))
        players = team.get("players")
        if not isinstance(players, list) or not 1 <= len(players) <= 32:
            raise ValueError("official_nba_player_array_missing_or_oversized")
        by_name, by_id = {}, set()
        for player in players:
            if not isinstance(player, dict):
                raise ValueError("invalid_nba_official_player_object")
            pid = player.get("personId")
            pn = canonical(player.get("name"))
            if (not str(pid).isdigit() or not pn or pn in by_name
                    or str(pid) in by_id):
                raise ValueError("duplicate_or_unknown_official_player_identity")
            by_id.add(str(pid))
            played = _played(player.get("played"))
            stats = player.get("statistics")
            if played and not isinstance(stats, dict):
                raise ValueError("missing_official_player_stats")
            extracted = {}
            if played:
                for m, field in (("points","points"), ("rebounds","reboundsTotal"),
                                 ("assists","assists"), ("steals","steals"), ("blocks","blocks")):
                    n = stats.get(field)
                    if type(n) is not int or not 0 <= n <= 100:
                        raise ValueError("invalid_nba_official_player_stat")
                    extracted[m] = n
                # Optional fields are not imputed when an official schema lacks them.
                three = stats.get("threePointersMade")
                if type(three) is int and 0 <= three <= 100:
                    extracted["threes_made"] = three
                minutes = stats.get("minutes")
                if isinstance(minutes, str):
                    match = re.fullmatch(r"PT(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", minutes)
                    if match and (match[1] is not None or match[2] is not None):
                        value = int(match[1] or 0) + float(match[2] or 0) / 60
                        if 0 < value <= 70:
                            extracted["minutes"] = round(value, 3)
            by_name[pn] = {"official_player_id": str(pid), "played": played,
                           "stats": extracted}
        result[side] = {"team_id": str(team_id), "players": by_name}
    return result


def compare_player_rows(espn, official, crosscheck):
    """Compare exact same-game same-side name only; never fill missing from odds."""
    if (not isinstance(espn, list) or not espn
            or not isinstance(official, dict)):
        raise ValueError("missing_two_source_nba_player_evidence")
    ids, output = set(), []
    by_side = {"home": {}, "away": {}}
    for row in espn:
        if not isinstance(row, dict) or row.get("event_id") != crosscheck["espn_research_event_id"]:
            raise ValueError("wrong_espn_player_game")
        pid, tid = row.get("player_id"), row.get("team_id")
        if not isinstance(pid, str) or not pid.isdigit() or not isinstance(tid, str) or not tid.isdigit():
            raise ValueError("invalid_espn_player_or_team_id")
        if pid in ids:
            raise ValueError("duplicate_espn_player_across_teams")
        ids.add(pid)
        side = None
        for s in ("home", "away"):
            if tid == crosscheck["_espn_team_ids"][s]:
                side = s
        if side is None:
            raise ValueError("espn_player_team_not_in_matchup")
        name = canonical(row.get("player_name"))
        if not name or name in by_side[side]:
            raise ValueError("missing_or_duplicate_espn_player_name")
        by_side[side][name] = row
    for side in ("home", "away"):
        for pn, e in by_side[side].items():
            matched = official[side]["players"].get(pn)
            item = {
                "record_type": SCHEMA, "league": "nba",
                "espn_event_id": crosscheck["espn_research_event_id"],
                "nba_official_game_id": crosscheck["official_nba_game_id"],
                "team_side": side, "player_name": e["player_name"],
                "espn_team_id": e["team_id"],
                "espn_player_id": e["player_id"],
                "nba_official_person_id": matched["official_player_id"] if matched else None,
                "espn_did_not_play": e["did_not_play"],
                "nba_official_played": matched["played"] if matched else None,
                "espn_postgame_minutes": e["minutes"],
                "stat_agreement": None,
                "es_submitted_points": e["points"],
                "source_observation_is_postgame": True,
                "independent_pregame_player_availability_verified": False,
                "independent_pregame_minutes_projection_verified": False,
                "historical_bookmaker_prop_settlement_verified": False,
                "qualified_for_player_prop_training": False,
                "model_player_prop_probability": None,
                "certified_prediction": False, "bet_ready": False,
                "champion_001_modified": False,
            }
            if matched is None:
                status = "no_exact_cross_provider_player_name_match"
            elif e["did_not_play"] is True and matched["played"] is False:
                status = "two_source_dnp_agreement_research_only"
            elif e["did_not_play"] is not False or matched["played"] is not True:
                status = "two_source_participation_disagreement"
            else:
                disagreements = [m for m in MARKETS
                                 if type(e.get(m)) is not int or
                                 e[m] != matched["stats"][m]]
                item["stat_agreement"] = {
                    m: e[m] == matched["stats"][m] if type(e.get(m)) is int else False
                    for m in MARKETS}
                item["corroborated_stats_research_only"] = {
                    m: e[m] for m in MARKETS if item["stat_agreement"][m]}
                for m in ("minutes", "threes_made"):
                    v = e.get(m)
                    if type(v) in (int, float) and v == matched["stats"].get(m):
                        item["corroborated_stats_research_only"][m] = v
                status = ("two_source_player_stats_agree_research_only"
                          if not disagreements else "two_source_player_stats_disagree")
            item["crosscheck_status"] = status
            output.append(item)
    return output


GAMEBOOK_COLUMNS = "POS MIN FG FGA 3P 3PA FT FTA OR DR TOT A PF ST TO BS +/- PTS"
GAMEBOOK_ROW = re.compile(
    r"^\s*\d{1,2}\s+(?P<name>.+?)\s{2,}(?:(?:G|F|C|G-F|F-G|C-F|F-C)\s+)?"
    r"(?:(?P<minutes>\d{1,2}):(?P<seconds>[0-5]\d)\s+(?P<stats>[-+\d\s]+)"
    r"|(?P<inactive>DNP|DND|NWT)\s*-\s*.+)$"
)


def parse_nba_gamebook_text(text, crosscheck):
    """Parse only the NBA final-box table, rejecting changed or partial layouts."""
    if not isinstance(text, str) or len(text) > 100_000:
        raise ValueError("invalid_gamebook_text")
    start = instant(crosscheck["official_nba_start_utc"]).astimezone(ZoneInfo("America/New_York"))
    header = f"{start:%A, %B} {start.day}, {start.year} "
    lines = text.splitlines()
    top = " ".join(" ".join(lines[:3]).split())
    if (not top.startswith("NATIONAL BASKETBALL ASSOCIATION")
            or "OFFICIAL SCORER'S REPORT FINAL BOX" not in top
            or not any(line.strip().startswith(header) for line in lines[:4])):
        raise ValueError("gamebook_final_or_date_mismatch")
    result, side, columns, ended = {}, None, False, False
    for line in lines[3:]:
        stripped = line.strip()
        if stripped.startswith("SCORE BY PERIOD"):
            ended = True
            break
        match = re.fullmatch(r"(VISITOR|HOME): (.+?) \(\d+-\d+\)", stripped)
        if match:
            side = "home" if match[1] == "HOME" else "away"
            if (side in result or nba_team_name(match[2]) != nba_team_name(crosscheck[side+"_team"])):
                raise ValueError("gamebook_team_mismatch")
            result[side] = {"players": {}}
            columns = False
            continue
        if side is None:
            continue
        if " ".join(stripped.split()) == GAMEBOOK_COLUMNS:
            if columns:
                raise ValueError("duplicate_gamebook_columns")
            columns = True
            continue
        if not re.match(r"^\d{1,2}\s+", stripped):
            continue
        row = GAMEBOOK_ROW.fullmatch(line)
        if not columns or row is None:
            raise ValueError("unexpected_gamebook_player_line")
        name = canonical(row["name"])
        players = result[side]["players"]
        if not name or name in players:
            raise ValueError("duplicate_gamebook_player")
        if row["inactive"]:
            stats = {}
        else:
            fields = list(map(int, row["stats"].split()))
            if (len(fields) != 16 or any(not 0 <= v <= 100 for v in fields[:14]+fields[15:])
                    or int(row["minutes"]) > 70 or fields[8] != fields[6]+fields[7]
                    or fields[15] != 2*fields[0]+fields[2]+fields[4]):
                raise ValueError("invalid_gamebook_player_stats")
            stats = dict(zip(("points", "rebounds", "assists", "steals", "blocks", "threes_made"),
                             (fields[i] for i in (15, 8, 9, 11, 13, 2))))
            stats["minutes"] = round(int(row["minutes"])+int(row["seconds"])/60, 3)
        # The official PDF contains names and jersey numbers, not NBA person IDs.
        players[name] = {"official_player_id": None, "played": not bool(row["inactive"]), "stats": stats}
    if not ended or set(result) != {"home", "away"}:
        raise ValueError("incomplete_gamebook_player_tables")
    for side, group in result.items():
        players = group["players"]
        if (not 5 <= len(players) <= 32 or sum(p["played"] for p in players.values()) < 5
                or sum(p["stats"].get("points", 0) for p in players.values())
                != crosscheck["official_nba_score"][side]):
            raise ValueError("gamebook_player_totals_do_not_reconcile")
    return result


def parse_nba_gamebook(raw, crosscheck):
    if (not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BYTES
            or not raw.startswith(b"%PDF")):
        raise ValueError("invalid_gamebook_bytes")
    result = subprocess.run(
        ["pdftotext", "-f", "1", "-l", "1", "-layout", "-", "-"],
        input=raw, capture_output=True, check=True, timeout=8,
    )
    return parse_nba_gamebook_text(result.stdout.decode("utf-8"), crosscheck)


def compare_one(crosscheck, espn_bytes, nba_bytes, observed, *, nba_source="nba"):
    validate_crosscheck(crosscheck, observed)
    if nba_source not in ("nba", "nba_gamebook"):
        raise ValueError("unknown_nba_boxscore_source")
    a = decode_source(espn_bytes)
    espn_rows = parse_summary(a, crosscheck["espn_research_event_id"],
                              observed.astimezone(timezone.utc).isoformat())
    competition = a["header"]["competitions"][0]
    if instant(competition.get("date")) != instant(crosscheck["official_nba_start_utc"]):
        raise ValueError("espn_boxscore_start_mismatch")
    espn_ids = {}
    for side in ("home", "away"):
        matches = [x for x in competition["competitors"]
                   if isinstance(x, dict) and x.get("homeAway") == side]
        if len(matches) != 1:
            raise ValueError("ambiguous_espn_competitor_side")
        team = matches[0].get("team")
        if not isinstance(team, dict) or not str(team.get("id")).isdigit():
            raise ValueError("missing_espn_team_id")
        if nba_team_name(team.get("displayName")) != nba_team_name(crosscheck[side+"_team"]):
            raise ValueError("mismatched_espn_game_team")
        score = matches[0].get("score")
        if isinstance(score, str) and score.isdecimal():
            score = int(score)
        if type(score) is not int or score != crosscheck["espn_published_score"][side]:
            raise ValueError("espn_boxscore_final_score_mismatch")
        espn_ids[side] = str(team["id"])
    if espn_ids["home"] == espn_ids["away"]:
        raise ValueError("same_espn_team_id_both_sides")
    trusted = dict(crosscheck)
    trusted["_espn_team_ids"] = espn_ids
    official = (parse_nba_official(decode_source(nba_bytes), crosscheck)
                if nba_source == "nba" else parse_nba_gamebook(nba_bytes, crosscheck))
    rows = compare_player_rows(espn_rows, official, trusted)
    for item in rows:
        item["event_start_utc"] = competition["date"]
        item["two_source_observed_at_utc"] = observed.astimezone(timezone.utc).isoformat()
        item["nba_boxscore_source"] = nba_source
        item["source_pair_sha256"] = {
            "espn": hashlib.sha256(espn_bytes).hexdigest(),
            nba_source: hashlib.sha256(nba_bytes).hexdigest(),
        }
    return rows



def alternative_boxscore_urls(row):
    """Canonical public pages for the exact reviewed game; source probes only."""
    from challenger_nba_injury_pdf_player_rows import TEAMS
    home = TEAMS[nba_team_name(row["home_team"])].lower()
    away = TEAMS[nba_team_name(row["away_team"])].lower()
    eid, gid = row["espn_research_event_id"], row["official_nba_game_id"]
    if not eid.isdigit() or not re.fullmatch(r"\d{10}", gid):
        raise ValueError("invalid_alternative_game_identity")
    eastern = instant(row["official_nba_start_utc"]).astimezone(ZoneInfo("America/New_York"))
    day = eastern.strftime("%d%m%y")
    pdf_day = eastern.strftime("%Y%m%d")
    return {
        "espn_public": "https://www.espn.com/nba/boxscore/_/gameId/" + eid,
        "nba_public": f"https://www.nba.com/game/{away}-vs-{home}-{gid}/box-score",
        "nba_gamebook": f"https://statsdmz.nba.com/pdfs/{pdf_day}/{pdf_day}_{away.upper()}{home.upper()}_book.pdf",
        "basketusa_public": f"https://www.basketusa.com/resultats/boxscore_{day}_{home}-{away}/",
    }


def fetch_public_boxscore_bytes(url):
    # Exact allowlisted routes; no proxies or access-control bypass, no retries.
    allowed = (
        r"https://www\.espn\.com/nba/boxscore/_/gameId/\d+",
        r"https://www\.nba\.com/game/[a-z]{3}-vs-[a-z]{3}-\d{10}/box-score",
        r"https://www\.basketusa\.com/resultats/boxscore_\d{6}_[a-z]{3}-[a-z]{3}/",
        r"https://statsdmz\.nba\.com/pdfs/(\d{8})/\1_[A-Z]{6}_book\.pdf",
    )
    if not isinstance(url, str) or not any(re.fullmatch(pattern, url) for pattern in allowed):
        raise ValueError("untrusted_public_boxscore_url")
    pdf = url.endswith("_book.pdf")
    req = Request(url, headers={"Accept":"application/pdf" if pdf else "text/html",
                                "User-Agent":"Mozilla/5.0"})
    with urlopen(req, timeout=8) as response:
        if response.geturl() != url:
            raise ValueError("noncanonical_public_boxscore_response")
        raw = response.read(MAX_BYTES+1)
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("missing_or_oversized_public_boxscore")
    if pdf and not raw.startswith(b"%PDF"):
        raise ValueError("non_pdf_gamebook_response")
    return raw


def source_status(exc):
    if isinstance(exc, HTTPError) and type(exc.code) is int:
        return "HTTP_" + str(exc.code)
    return type(exc).__name__


def _capture_bytes(fetcher, url):
    raw = fetcher(url)
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("missing_or_oversized_original_boxscore")
    return raw



def run(crosschecks, fetcher=fetch_json_bytes, now=None, max_games=MAX_GAMES,
        *, source_archive=None, public_fetcher=None):
    supplied_clock = now is not None
    now = now or datetime.now(timezone.utc)
    selected = choose_games(crosschecks, now, max_games)
    results, diagnostics, raws, reasons = [], [], {}, Counter()
    gamebook_matches = 0
    for row in selected:
        espn_id, nba_id = row["espn_research_event_id"], row["official_nba_game_id"]
        observed_sources = {}
        originals = {}
        first_error = None
        for source, url in (("espn", SUMMARY_BASE + espn_id), ("nba", official_url(nba_id))):
            try:
                originals[source] = _capture_bytes(fetcher, url)
                observed_sources[source] = {"url":url,"status":"bytes_retrieved_unparsed",
                    "observed_at_utc":(now if supplied_clock else datetime.now(timezone.utc)).isoformat()}
            except (ValueError, TypeError, KeyError, OSError, TimeoutError,
                    OverflowError, UnicodeError) as exc:
                observed_sources[source] = {"url":url,"status":source_status(exc)}
                if first_error is None:
                    first_error = exc
        if first_error is None:
            try:
                observed = now if supplied_clock else datetime.now(timezone.utc)
                compared = compare_one(row, originals["espn"], originals["nba"], observed)
                raws[espn_id] = dict(originals)
                results.extend(compared)
                status = "two_sources_parsed_for_player_review_only"
            except (ValueError, TypeError, KeyError, OSError, TimeoutError,
                    OverflowError, UnicodeError) as exc:
                status = "blocked_" + type(exc).__name__
        else:
            status = "blocked_" + type(first_error).__name__
        if status != "two_sources_parsed_for_player_review_only" and public_fetcher is not None:
            # The public pages and gamebook are separately archived as unparsed
            # alternatives. Their existence is not a match of player stats.
            for source, url in alternative_boxscore_urls(row).items():
                try:
                    originals[source] = _capture_bytes(public_fetcher, url)
                    observed_sources[source] = {"url":url,"status":"bytes_retrieved_unparsed",
                        "observed_at_utc":(now if supplied_clock else datetime.now(timezone.utc)).isoformat()}
                except (ValueError, TypeError, KeyError, OSError, TimeoutError,
                        OverflowError, UnicodeError) as exc:
                    observed_sources[source] = {"url":url,"status":source_status(exc)}
            if {"espn", "nba_gamebook"} <= originals.keys():
                try:
                    observed = now if supplied_clock else datetime.now(timezone.utc)
                    compared = compare_one(row, originals["espn"], originals["nba_gamebook"],
                                           observed, nba_source="nba_gamebook")
                    raws[espn_id] = {k: originals[k] for k in ("espn", "nba_gamebook")}
                    results.extend(compared)
                    gamebook_matches += 1
                    observed_sources["nba_gamebook"]["player_comparison"] = "parsed_research_only"
                    status = "two_sources_parsed_for_player_review_only"
                except (ValueError, TypeError, KeyError, OSError, UnicodeError,
                        subprocess.SubprocessError) as exc:
                    observed_sources["nba_gamebook"]["player_comparison"] = "blocked_" + type(exc).__name__
        for source, raw in originals.items():
            observed_sources[source]["sha256"] = hashlib.sha256(raw).hexdigest()
            observed_sources[source]["byte_count"] = len(raw)
            if source_archive is not None:
                source_archive[espn_id+"_"+source+".bin"] = raw
        diagnostics.append({"espn_event_id": espn_id, "official_nba_game_id": nba_id,
                            "state": status, "source_observations":observed_sources})
        reasons[status] += 1
    report = {
        "stage": "challenger_nba_two_publisher_player_boxscore_review_only",
        "observed_at_utc": now.astimezone(timezone.utc).isoformat(),
        "official_nba_boxscore_source": NBA_BOX_URL,
        "espn_summary_source": SUMMARY_BASE,
        "games_checked": len(selected), "games_with_two_parseable_sources":
            reasons["two_sources_parsed_for_player_review_only"],
        "player_rows_for_manual_review": len(results),
        "games_compared_using_nba_gamebook": gamebook_matches,
        "statuses": dict(sorted(reasons.items())),
        "player_statuses": dict(sorted(Counter(x["crosscheck_status"] for x in results).items())),
        "game_diagnostics": diagnostics,
        "original_byte_hashes": {event: {source: hashlib.sha256(raw).hexdigest()
                                         for source, raw in files.items()}
                                for event, files in raws.items()},
        "independently_verified_pregame_player_availability": 0,
        "qualified_prop_training_observations": 0,
        "trained_player_prop_probability_models": 0,
        "certified_champion_001_predictions": 0,
        "certified_challenger_001_predictions": 0,
        "positive_ev_player_props": 0,
        "bet_ready_selections": 0, "automated_bets_placed": 0,
        "champion_001_modified": False,
        "warning": ("Two retrospective boxscores can corroborate a player's result "
                    "but do NOT establish pregame injury/activity, minutes forecast, "
                    "bookmaker void/push/OT settlement, sportsbook price, "
                    "or a trained prop probability."),
    }
    return results, report, raws


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--official-crosschecks", required=True)
    p.add_argument("--output-dir", default="prospective_validation")
    p.add_argument("--max-games", type=int, default=MAX_GAMES)
    args = p.parse_args(argv)
    src = Path(args.official_crosschecks)
    if not src.is_file():
        raise FileNotFoundError("missing_nba_official_score_crosscheck_file")
    rows = [json.loads(s) for s in src.read_text(encoding="utf8").splitlines() if s.strip()]
    source_archive = {}
    compared, report, originals = run(rows, max_games=args.max_games,
        source_archive=source_archive, public_fetcher=fetch_public_boxscore_bytes)
    folder = Path(args.output_dir)
    folder.mkdir(parents=True, exist_ok=True)
    (folder/"nba_player_two_source_review.jsonl").write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in compared), encoding="utf8")
    (folder/"nba_player_two_source_report.json").write_text(
        json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf8")
    if originals:
        root = folder/"nba_player_original_source_bytes"
        root.mkdir(parents=True, exist_ok=True)
        for eid, srcs in sorted(originals.items()):
            for source, raw in sorted(srcs.items()):
                suffix = ".pdf" if source == "nba_gamebook" else ".json"
                file = root/(eid+"_"+source+suffix)
                if file.exists():
                    raise FileExistsError("refusing_to_overwrite_nba_player_source_bytes")
                file.write_bytes(raw)
    if source_archive:
        root = folder/"nba_player_source_observations_unparsed"
        root.mkdir(parents=True, exist_ok=True)
        for name, raw in sorted(source_archive.items()):
            with (root/name).open("xb") as stream:
                stream.write(raw)
    print(json.dumps({"nba_games_reviewed": report["games_checked"],
                      "player_rows_for_manual_review": report["player_rows_for_manual_review"],
                      "qualified_prop_training_observations": 0, "certified_player_props": 0}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
