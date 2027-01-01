"""Offline, fail-closed adapter for existing collector.py SharpAPI DK JSONL.
No network requests, no invented odds, no model predictions.
"""
import argparse
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from archive_contract import validate

def convert(source, destination):
    source=Path(source)
    if not source.is_file() or not source.name.startswith("sharpapi_dk_") or source.suffix!=".jsonl":
        raise ValueError("Expected original sharpapi_dk_*.jsonl capture")
    groups=defaultdict(list)
    rejected=0
    for line in source.read_text(encoding="utf8").splitlines():
        if not line.strip():continue
        try:
            row=json.loads(line)
            sport=validate(row)
            groups[sport].append(row)
        except (ValueError,TypeError,KeyError,AttributeError,json.JSONDecodeError):
            rejected+=1
    dest=Path(destination)
    dest.mkdir(parents=True,exist_ok=True)
    stamp=source.stem.removeprefix("sharpapi_dk_")
    created=[]
    for sport,rows in sorted(groups.items()):
        target=dest/f"{sport}_{stamp}.jsonl"
        if target.exists():raise FileExistsError(str(target))
        target.write_text("".join(json.dumps(row,sort_keys=True)+"\n" for row in rows),encoding="utf8")
        created.append(str(target))
    return {"created":created,"accepted":sum(map(len,groups.values())),"rejected":rejected,"status":"HOLD","certified_takes":0}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--input",required=True)
    p.add_argument("--output-dir",default="snapshots")
    a=p.parse_args()
    print(json.dumps(convert(a.input,a.output_dir),indent=2))
