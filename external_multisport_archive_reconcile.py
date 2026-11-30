"""Fail-closed reconciliation of independently collected ESPN finals against archived NBA candidates."""
import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


def reconcile(external, archived):
    by_id = {}
    duplicates = set()
    for row in external:
        key = (row.get("sport"), str(row.get("event_id", row.get("espn_event_id", ""))))
        if not key[1] or not key[1].isdigit():
            continue
        if key in by_id:
            duplicates.add(key)
        else:
            by_id[key] = row
    if not external or not archived:
        raise ValueError("external results and archived candidates must both be nonempty")
    results = []
    counts = Counter()
    for row in archived:
        key = (str(row.get("league", row.get("sport", ""))).lower(), str(row.get("event_id", "")))
        if key in duplicates:
            state = "external_duplicate_quarantined"
        elif key not in by_id:
            state = "external_game_missing"
        else:
            ext = by_id[key]
            score = row.get("published_score_only") or {}
            home, away = ext.get("home") or {}, ext.get("away") or {}
            try:
                matching_score = (int(home.get("score")) == score.get("home")
                                  and int(away.get("score")) == score.get("away"))
            except (TypeError, ValueError):
                matching_score = False
            matching_names = (home.get("team") == row.get("home_team")
                              and away.get("team") == row.get("away_team"))
            try:
                start1 = datetime.fromisoformat(str(ext.get("start_utc", "")).replace("Z", "+00:00"))
                start2 = datetime.fromisoformat(str(row.get("start_utc", "")).replace("Z", "+00:00"))
                matching_time = abs((start1 - start2).total_seconds()) <= 1800
            except (TypeError, ValueError):
                matching_time = False
            state = ("published_result_agreement_research_only"
                     if matching_score and matching_names and matching_time
                     else "identity_or_score_conflict_quarantined")
        counts[state] += 1
        results.append({"league": key[0], "event_id": key[1], "status": state,
                        "training_qualified": False, "bet_ready": False})
    report = {"archived_records_checked": len(archived), "external_records_checked": len(external),
              "external_duplicate_keys": len(duplicates), "by_status": dict(sorted(counts.items())),
              "qualified_training_records": 0, "bet_ready_selections": 0,
              "champion_001_modified": False, "research_only": True}
    return results, report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--external-dir", required=True)
    parser.add_argument("--archive", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    archive = Path(args.archive)
    if not archive.is_file():
        raise FileNotFoundError("archive required; never report zero matches as successful reconciliation")
    external = []
    for path in sorted(Path(args.external_dir).glob("*_finals.jsonl")):
        for line in path.read_text().splitlines():
            if line.strip():
                external.append(json.loads(line))
    archived = [json.loads(line) for line in archive.read_text().splitlines() if line.strip()]
    rows, report = reconcile(external, archived)
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "external_archive_reconciliation.jsonl").write_text(
        "".join(json.dumps(x, sort_keys=True) + "\n" for x in rows))
    (out / "summary.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
