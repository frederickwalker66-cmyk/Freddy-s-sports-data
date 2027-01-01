"""Offline adapter: split an existing SharpAPI DK archive into sport-isolated research snapshots.

No provider calls. Preserve the original archive unchanged. Output is HOLD-only.
"""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path

from archive_contract import SPORTS, validate

def split(source, destination):
    src=Path(source)
    if not src.is_file() or not src.name.startswith("sharpapi_dk_") or src.suffix!=".jsonl":
        raise ValueError("Expected existing sharpapi_dk_*.jsonl archive")
    rows=defaultdict(list)
    rejected=0
    for line in src.read_text(encoding="utf8").splitlines():
        if not line.strip():
            continue
        try:
            row=json.loads(line)
            league=validate(row)
            rows[league].append(row)
        except (ValueError,TypeError,KeyError,AttributeError):
            rejected+=1
    if not rows:
        raise ValueError("No qualified archived observations; nothing written")
    dest=Path(destination)
    dest.mkdir(parents=True,exist_ok=True)
    suffix=src.stem.removeprefix("sharpapi_dk_")
    written={}
    for sport,items in sorted(rows.items()):
        target=dest/f"{sport}_{suffix}.jsonl"
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite existing evidence: {target}")
        target.write_text("".join(json.dumps(r,sort_keys=True)+"\n" for r in items),encoding="utf8")
        written[sport]=len(items)
    return {"sport_rows":written,"rejected_rows":rejected,"source_file":src.name,"research_only":True,"certified_takes":0}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--input",required=True)
    p.add_argument("--output-dir",default="snapshots")
    a=p.parse_args()
    print(json.dumps(split(a.input,a.output_dir),sort_keys=True))
