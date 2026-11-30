"""Offline SportsGameOdds capture accounting; never infers provider billing."""
import argparse
import json
from pathlib import Path


def audit(directory):
    files = sorted(Path(directory).glob("sportsgameodds_dk_*.summary.json"))
    captures = []
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        pages = data.get("pages", [])
        if not isinstance(pages, list):
            raise ValueError("Invalid capture page records")
        observed = sum(int(p["events_returned"]) for p in pages)
        if observed < 0 or any(int(p["events_returned"]) < 0 for p in pages):
            raise ValueError("Negative event count")
        captures.append({"capture": path.name, "started_at_utc": data.get("started_at_utc"),
                         "pages_requested": len(pages), "events_returned": observed,
                         "quotes_recorded": data.get("quotes_recorded", 0)})
    return {"source": "sportsgameodds_v2", "capture_count": len(captures),
            "total_pages_requested": sum(x["pages_requested"] for x in captures),
            "total_events_returned": sum(x["events_returned"] for x in captures),
            "provider_billed_objects": None, "provider_remaining_quota": None,
            "quota_certified": False,
            "note": "Offline observations only. Provider minimums and actual billed objects are not independently known. No API requests made.",
            "captures": captures}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--snapshots", default="snapshots")
    p.add_argument("--output", default="validation_sgo/usage_audit.json")
    a = p.parse_args()
    result = audit(a.snapshots)
    dest = Path(a.output)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "captures"}, sort_keys=True))


if __name__ == "__main__":
    main()
