"""Strict per-sport research timeline generation; nonzero exit on missing evidence."""
import json
import subprocess
import sys
from pathlib import Path

SPORTS = ("nba", "nfl", "nhl", "mlb", "ncaaf", "ncaab", "mls", "uefa_champions_league")
OUT = Path("sharp-edge-pro/output")
OUT.mkdir(parents=True, exist_ok=True)
failures = []

for sport in SPORTS:
    candidates = [
        p for p in Path("snapshots").glob("*.jsonl")
        if p.is_file() and p.name.startswith((sport + "_", sport + "-", sport + "."))
    ]
    if not candidates:
        (OUT / f"{sport}_timeline.json").write_text(
            json.dumps({"sport": sport, "status": "HOLD", "certified_takes": 0,
                        "reason": "No sport-matched archived odds snapshot available", "markets": []}) + "\n"
        )
        failures.append(f"{sport}: missing sport-specific snapshot")
        continue

    # Choose newest by modification time, never a different sport's file.
    snapshot = max(candidates, key=lambda p: (p.stat().st_mtime_ns, p.name))
    result = subprocess.run(
        [sys.executable, "sharp-edge-pro/run_sport.py", "--sport", sport, "--input", str(snapshot)],
        check=False,
    )
    output = OUT / f"{sport}_timeline.json"
    if result.returncode:
        failures.append(f"{sport}: processor failed")
        continue
    try:
        report = json.loads(output.read_text())
        assert report.get("sport") == sport
        assert len(report.get("markets", [])) > 0, "No matching observations"
        assert report.get("status") == "HOLD" and report.get("certified_takes") == 0
    except (OSError, ValueError, AssertionError) as exc:
        failures.append(f"{sport}: invalid or empty output: {exc}")

for failure in failures:
    print(f"::error title=Timeline evidence gate::{failure}", file=sys.stderr)
print(f"Research-only HOLD timeline generation: {len(SPORTS)-len(failures)}/{len(SPORTS)} sports have matching observations.")
print("HOLD does not mean certified or model-ready.")
sys.exit(1 if failures else 0)
