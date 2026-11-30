"""Fail-closed audit of NBA scoring inputs; no synthetic evidence or model changes."""
import json
from datetime import datetime, timezone
from pathlib import Path

REQUIRED = {
    "qualified_history": "prediction_input/qualified_nba_history.jsonl",
    "future_candidate": "prediction_input/nba_future_candidate.json",
    "challenger_model": "prediction_input/challenger_nba_model.json",
}

def audit(root=Path(".")):
    result = {"status": "HOLD", "certified_take_count": 0,
              "champion_001_modified": False, "inputs": {}, "blockers": []}
    for key, relative in REQUIRED.items():
        p = root / relative
        entry = {"path": relative, "present": p.is_file() and p.stat().st_size > 0}
        if entry["present"] and key == "qualified_history":
            try:
                lines = [line for line in p.read_text().splitlines() if line.strip()]
                entry["nonempty_valid_jsonl"] = bool(lines) and all(isinstance(json.loads(line), dict) for line in lines)
                entry["record_count"] = len(lines)
            except (OSError, ValueError, TypeError):
                entry["nonempty_valid_jsonl"] = False
        if entry["present"] and key != "qualified_history":
            try:
                obj = json.loads(p.read_text())
                entry["valid_json_object"] = isinstance(obj, dict)
                if key == "future_candidate" and isinstance(obj, dict):
                    entry["required_fields_present"] = all(obj.get(k) for k in ("event_id", "start_utc"))
                    try:
                        start = datetime.fromisoformat(obj["start_utc"].replace("Z", "+00:00"))
                        entry["future_event_utc"] = start.tzinfo is not None and start.astimezone(timezone.utc) > datetime.now(timezone.utc)
                    except (KeyError, AttributeError, ValueError, TypeError):
                        entry["future_event_utc"] = False
                if key == "challenger_model" and isinstance(obj, dict):
                    entry["challenger_only"] = obj.get("lane") == "Challenger-001" and obj.get("champion_001_modified") is False
            except (OSError, ValueError):
                entry["valid_json_object"] = False
        if not entry["present"] or any(v is False for k,v in entry.items() if k not in ("path", "present")):
            result["blockers"].append(key)
        result["inputs"][key] = entry
    if not result["blockers"]:
        result["status"] = "INPUT_FILES_PRESENT_UNCERTIFIED"
    return result

if __name__ == "__main__":
    output = Path("prediction_output/nba_input_audit.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    result = audit()
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, sort_keys=True))
