"""Persist ESPN completed-game research into a deduplicated Git history branch.

Never certifies predictions or changes model training inputs.
"""
import json
import sys
from pathlib import Path

def merge(source, destination):
    source = Path(source)
    destination = Path(destination)
    if not source.is_dir():
        raise ValueError("missing collection directory")
    counts = {}
    for path in sorted(source.glob("*_finals.jsonl")):
        sport = path.name.removesuffix("_finals.jsonl")
        incoming = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        if not incoming:
            counts[sport] = {"incoming": 0, "new": 0, "stored": 0}
            continue
        target = destination / f"{sport}_finals.jsonl"
        previous = [json.loads(line) for line in target.read_text().splitlines() if line.strip()] if target.exists() else []
        by_id = {}
        for row in previous:
            key = str(row.get("event_id", ""))
            if not key.isdigit() or row.get("sport") != sport:
                raise ValueError(f"invalid archived identity in {sport}")
            if key in by_id and by_id[key] != row:
                raise ValueError(f"conflicting archived duplicate {sport}/{key}")
            by_id[key] = row
        new = 0
        for row in incoming:
            key = str(row.get("event_id", ""))
            if not key.isdigit() or row.get("sport") != sport or row.get("research_only") is not True or row.get("training_qualified") is not False:
                raise ValueError(f"invalid research row in {sport}")
            if key not in by_id:
                by_id[key] = row
                new += 1
            elif (by_id[key].get("home", {}).get("score") != row.get("home", {}).get("score")
                  or by_id[key].get("away", {}).get("score") != row.get("away", {}).get("score")
                  or by_id[key].get("start_utc") != row.get("start_utc")):
                raise ValueError(f"published outcome conflict {sport}/{key}; manual review required")
        destination.mkdir(parents=True, exist_ok=True)
        target.write_text("".join(json.dumps(by_id[k], sort_keys=True) + "\n" for k in sorted(by_id)))
        counts[sport] = {"incoming": len(incoming), "new": new, "stored": len(by_id)}
    if not counts:
        raise ValueError("no sport result files found")
    report = {"research_only": True, "training_qualified": False,
              "champion_001_modified": False, "sports": counts}
    print(json.dumps(report, sort_keys=True))
    return report

if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: persist_external_results.py SOURCE_DIR DEST_DIR")
    merge(sys.argv[1], sys.argv[2])
