"""Research-only historical coverage report; never certifies predictions."""
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


def coverage(root):
    result = {"stage": "external_historical_coverage_audit",
              "generated_at_utc": datetime.now(timezone.utc).isoformat(),
              "research_only": True, "qualified_training_records": 0,
              "champion_001_modified": False, "sports": {}}
    for sport in ("nba", "nfl", "mlb", "nhl", "wnba", "ncaab", "ncaaf", "mls"):
        path = Path(root) / f"{sport}_finals.jsonl"
        dates = Counter()
        ids = set()
        duplicates = 0
        for line in path.read_text().splitlines() if path.exists() else []:
            if not line.strip():
                continue
            row = json.loads(line)
            event = str(row.get("event_id", ""))
            if row.get("sport") != sport or not event.isdigit():
                raise ValueError(f"invalid archive identity in {sport}")
            if event in ids:
                duplicates += 1
            ids.add(event)
            date = str(row.get("start_utc", ""))[:10]
            if len(date) != 10:
                raise ValueError(f"missing event date in {sport}")
            dates[date] += 1
        result["sports"][sport] = {
            "unique_completed_games": len(ids),
            "duplicate_rows": duplicates,
            "first_game_date": min(dates) if dates else None,
            "last_game_date": max(dates) if dates else None,
            "dates_with_completed_games": len(dates),
            "days_without_games_not_classified_as_failures": True,
            "collection_history_complete": False,
        }
        if duplicates:
            raise ValueError(f"duplicate archived game IDs in {sport}")
    return result


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: external_history_coverage.py ARCHIVE_DIR OUTPUT_JSON")
    report = coverage(sys.argv[1])
    target = Path(sys.argv[2])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(report, sort_keys=True))
