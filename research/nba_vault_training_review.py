"""Join unchanged vault archives for NBA training review, never self-attest."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZipFile

from challenger_backtest import timestamp
from challenger_nba_history_qualification import REQUIRED
from challenger_nba_official_final_crosscheck import RESEARCH_STATUS
from challenger_prospective_pregame import identity_key
from challenger_nba_probability import MIN_TRAIN, MIN_TEST, train_engine

PRE = "prospective_pregame/prospective_event_evidence.jsonl"
WORK = "prospective_validation/nba_independent_evidence_training_worklist.jsonl"
OFFICIAL = "prospective_validation/nba_original_daily_score_fallback_review.jsonl"
MAX_ARCHIVES = 100
MAX_MEMBER = 24_000_000


def lines(archive, path):
    found = [i for i in archive.infolist() if i.filename == path]
    if len(found) != 1 or found[0].file_size > MAX_MEMBER:
        raise ValueError("missing, duplicate or oversized evidence member: " + path)
    return [json.loads(line) for line in archive.read(found[0]).splitlines() if line.strip()]


def key(row, date_field):
    teams = tuple(identity_key(row.get(side + "_team"), "nba") for side in ("home", "away"))
    if not all(teams) or teams[0] == teams[1]:
        raise ValueError("invalid NBA teams")
    return (timestamp(row[date_field]), *teams)


def game_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,20}", value):
        raise ValueError("invalid game identity")
    return value


def scores(value):
    if not isinstance(value, dict) or set(value) != {"home", "away"}:
        raise ValueError("invalid final score shape")
    result = value["home"], value["away"]
    if any(type(i) is not int or not 0 <= i <= 999 for i in result) or result[0] == result[1]:
        raise ValueError("invalid NBA final score values")
    return result


def reconcile(vault, indexes):
    snapshots, finals, identities = defaultdict(dict), defaultdict(list), defaultdict(set)
    seen, rows = set(), []
    counters = Counter()
    for meta in indexes:
        name = meta["file"]
        match = re.fullmatch(r"fpai-challenger-prospective-(evidence|outcome-validation)-(\d+)-a(\d+)\.zip", name)
        if not match:
            continue
        if match[2] != str(meta["source_run_id"]) or match[3] != str(meta["github_artifact_id"]):
            raise ValueError("archive identity mismatch")
        artifact_id = match[3]
        if artifact_id in seen:
            raise ValueError("duplicate artifact in archive manifest")
        seen.add(artifact_id)
        if len(seen) > MAX_ARCHIVES:
            raise ValueError("too many vault archives for one review")
        path = vault / name
        if path.is_symlink() or not 0 < path.stat().st_size <= 15 * 1024 * 1024:
            raise ValueError("invalid archive size or path")
        raw = path.read_bytes()
        if len(raw) != meta["bytes"] or hashlib.sha256(raw).hexdigest() != meta["sha256"]:
            raise ValueError("archive digest mismatch")
        with ZipFile(path) as z:
            if match[1] == "evidence":
                for p in lines(z, PRE):
                    if p.get("league") != "nba":
                        continue
                    if (p.get("record_type") != "prospective_evidence_snapshot_research_only"
                            or any(p.get(flag) is not False for flag in ("qualified_for_challenger_backtest","bet_ready","champion_001_modified"))
                            or p.get("model_probability") is not None):
                        raise ValueError("unsafe pregame record")
                    eid = game_id(p["espn_schedule_event_id"])
                    identity = key(p, "event_start_utc")
                    capture = timestamp(p["snapshot_completed_at_utc"])
                    if not capture < identity[0]:
                        raise ValueError("pregame snapshot was not before tipoff")
                    identities[identity].add(eid)
                    value = (identity, p.get("home_team_form"), p.get("away_team_form"))
                    old = snapshots[eid].setdefault(capture, (value, set()))
                    if old[0] != value:
                        raise ValueError("same game and snapshot time disagree")
                    old[1].add(artifact_id)
                    counters["pregame_observations"] += 1
            else:
                by_game = {}
                for o in lines(z, OFFICIAL):
                    eid = game_id(o["espn_research_event_id"])
                    if eid in by_game:
                        raise ValueError("duplicate official comparison within archive")
                    by_game[eid] = o
                for f in lines(z, WORK):
                    if (f.get("record_type") != "challenger_nba_independent_review_worklist_only"
                            or f.get("league") != "nba"
                            or any(f.get(flag) is not False for flag in ("training_eligible","qualified_for_challenger_backtest","certified_prediction","bet_ready","champion_001_modified"))):
                        raise ValueError("unsafe outcome record")
                    eid = game_id(f["espn_event_id"])
                    ident = key(f, "start_utc")
                    observed = timestamp(f["espn_published_final_seen_utc"])
                    capture = timestamp(f["original_snapshot_utc"])
                    if not capture < ident[0] < observed:
                        raise ValueError("nonchronological outcome evidence")
                    score = scores(f["published_score_only"])
                    o = by_game[eid]
                    official_status = o["crosscheck_status"]
                    if (f["nba_score_second_source_status"] != official_status or
                            o["espn_published_score"] != f["published_score_only"] or
                            any(identity_key(o.get(side + "_team"), "nba") != ident[i] for i,side in [(1,"home"),(2,"away")]) or
                            o.get("training_row_qualified") is not False):
                        raise ValueError("outcome and official review disagree")
                    agrees = (official_status == RESEARCH_STATUS and scores(o["official_nba_score"]) == score)
                    official_id = game_id(o["official_nba_game_id"]) if agrees else None
                    explicit_conflict = any(s in official_status for s in ("disagree","conflict","ambiguous","duplicate"))
                    identities[ident].add(eid)
                    finals[eid].append((ident, capture, score, official_id, explicit_conflict, artifact_id))
                    counters["outcome_observations"] += 1
    by_teams = defaultdict(set)
    by_official = defaultdict(set)
    for ident, eids in identities.items():
        by_teams[(ident[0].date(), *sorted(ident[1:]))].update(eids)
    for eid, observations in finals.items():
        for _,_,_,oid,_,_ in observations:
            if oid:
                by_official[oid].add(eid)
    alias = set().union(*(ids for ids in [*by_teams.values(), *by_official.values()] if len(ids)>1))
    for eid in sorted(set(snapshots)|set(finals)):
        ss, ff = snapshots.get(eid, {}), finals.get(eid, [])
        ident = {v[0][0] for v in ss.values()} | {f[0] for f in ff}
        conflict = (eid in alias or len(ident)!=1 or len({f[2] for f in ff})>1 or
                    len({f[3] for f in ff if f[3]})>1 or any(f[4] for f in ff))
        paired = [f for f in ff if f[1] in ss]
        corroborated = [f for f in paired if f[3]]
        if conflict:
            stage = "quarantined_identity_or_score_conflict"
        elif corroborated:
            stage = "exact_pregame_with_two_published_finals_research_only"
        elif paired:
            stage = "exact_pregame_with_espn_final_only"
        elif ff:
            stage = "original_exact_pregame_snapshot_not_in_vault"
        else:
            stage = "awaiting_archived_final"
        counters[stage] += 1
        missing = list(REQUIRED)
        if corroborated and not conflict:
            missing.remove("published_score_second_source_agreement")
        rows.append({"event_id":eid,"review_status":stage,"missing_evidence":missing,
                     "pregame_artifact_ids":sorted({a for _,ids in ss.values() for a in ids}),
                     "outcome_artifact_ids":sorted({f[5] for f in ff}),"training_eligible":False})
    report = {"status":"HOLD_UNVERIFIED_VAULT_EVIDENCE", "archives_verified":len(seen),
              "unique_nba_events_seen":len(rows), "counts":dict(counters),
              "qualified_training_games":0,"qualified_holdout_games":0,
              "training_games_required":MIN_TRAIN,"holdout_games_required":MIN_TEST,
              "vault_rows_written_to_training_input":0,"champion_001_modified":False}
    return rows, report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--vault", required=True, type=Path)
    p.add_argument("--index", required=True, nargs="+", type=Path)
    p.add_argument("--output-dir", required=True, type=Path)
    args = p.parse_args()
    entries = []
    for i in args.index:
        entries.extend(json.loads(i.read_text())["files"])
    rows, report = reconcile(args.vault, entries)
    # Run the existing gate with no independently approved input. Never write a
    # fake zero-row training file or pass research rows to the fitter.
    from datetime import datetime, timezone
    gate, model = train_engine([], as_of=datetime.now(timezone.utc))
    if model is not None:
        raise RuntimeError("empty evidence incorrectly produced a model")
    report["native_training_gate"] = gate["result"]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir/"nba_vault_training_review.json").write_text(json.dumps(report, indent=2)+"\n")
    (args.output_dir/"nba_vault_game_review.jsonl").write_text("".join(json.dumps(x)+"\n" for x in rows))
    print(json.dumps(report))


if __name__ == "__main__":
    main()
