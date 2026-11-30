"""Consolidated, fail-closed B+ readiness report; reuses existing Freddy's Picks AI evidence."""
import argparse
import json
from pathlib import Path
from research.nba_input_audit import audit

COMPONENTS = {
    "historical_ingestion": "research/nba_historical_ingestion.py",
    "native_probability_engine": "challenger_nba_probability.py",
    "odds_preflight": ".github/workflows/nba-production-odds-preflight.yml",
    "sharp_edge_board": "research/universal_sharp_edge_board.py",
    "prospective_validation": "research/nba_prospective_accuracy.py",
}
ARTIFACTS = {
    "prediction_forecasts": "prediction_output/predictions.json",
    "certification": "prediction_output/independent_certification.json",
    "historical_training_report": "challenger_results/nba_probability/report.json",
}
def report(root=Path(".")):
    root = Path(root)
    nba = audit(root)
    components = {name: (root / path).is_file() for name, path in COMPONENTS.items()}
    artifacts = {}
    for name, path in ARTIFACTS.items():
        file = root / path
        entry = {"present": file.is_file(), "path": path}
        if file.is_file():
            try:
                value = json.loads(file.read_text(encoding="utf-8"))
                entry["valid_json"] = isinstance(value, dict)
                if name == "prediction_forecasts" and isinstance(value, dict):
                    entry["forecast_count"] = len(value.get("forecasts", [])) if isinstance(value.get("forecasts", []), list) else 0
                if name == "certification" and isinstance(value, dict):
                    entry["certified_take_count"] = value.get("certified_take_count", 0)
            except (ValueError, OSError):
                entry["valid_json"] = False
        artifacts[name] = entry
    steps = {
        "recover_history": {"implemented": components["historical_ingestion"], "ready": "qualified_history" not in nba["blockers"]},
        "native_forecasts": {"implemented": components["native_probability_engine"], "ready": "challenger_model" not in nba["blockers"] and "future_candidate" not in nba["blockers"]},
        "verified_live_odds": {"implemented": components["odds_preflight"], "ready": False, "reason": "Requires timestamped authenticated executable DraftKings quote"},
        "sharp_reverse_edge": {"implemented": components["sharp_edge_board"], "ready": False, "reason": "Native EV and timestamped opening/current prices not verified"},
        "prospective_validation": {"implemented": components["prospective_validation"], "ready": False, "reason": "Prospective sample and settled outcome metrics not established"},
    }
    blockers = [name for name, value in steps.items() if not value["ready"]]
    return {"status": "HOLD" if blockers else "RESEARCH_READY_UNCERTIFIED",
            "champion_001_modified": False, "certified_take_count": 0,
            "nba_input_audit": nba, "existing_components": components,
            "artifacts": artifacts, "five_improvements": steps,
            "remaining_blockers": blockers,
            "note": "Workflow success does not establish model accuracy, sportsbook execution, or profitable TAKE."}
def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, default=Path("."))
    p.add_argument("--output", type=Path, default=Path("prediction_output/bplus_readiness.json"))
    args = p.parse_args()
    result = report(args.root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "remaining_blockers": result["remaining_blockers"]}))
if __name__ == "__main__":
    main()
