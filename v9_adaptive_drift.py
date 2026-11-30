"""Research-only chronological drift diagnostics; never certifies wagers."""
from collections import defaultdict
from math import log
from v9_drift_statistics import assess
from v8_forward_calibration import load_original_pairs

def metrics(rows):
    n = len(rows)
    return {
        "n": n,
        "brier": sum((r["p"]-r["y"])**2 for r in rows)/n,
        "log_loss": -sum(r["y"]*log(r["p"])+(1-r["y"])*log(1-r["p"]) for r in rows)/n,
        "accuracy": sum((r["p"]>=.5)==bool(r["y"]) for r in rows)/n,
    }

def analyze_database(path):
    pairs, counts = load_original_pairs(path)
    groups = defaultdict(list)
    for row in pairs:
        groups[row["version"]].append(row)
    models = []
    for version, rows in sorted(groups.items()):
        rows.sort(key=lambda r:(r["start"],r["id"]))
        result = {"model_version":version,"graded":len(rows),"status":"HOLD_INSUFFICIENT_EVIDENCE"}
        if len(rows)>=600:
            recent = rows[-100:]
            baseline = rows[-600:-100]
            if baseline[-1]["start"] < recent[0]["start"] and baseline[-1]["date_et"] != recent[0]["date_et"]:
                a,b = metrics(baseline),metrics(recent)
                result.update(baseline=a,recent=b,early_warning=metrics(recent[-50:]),
                              brier_delta=b["brier"]-a["brier"],
                              log_loss_delta=b["log_loss"]-a["log_loss"],
                              status="DESCRIPTIVE_REVIEW_ONLY",
                              statistical_assessment=assess(baseline,recent))
        models.append(result)
    return {"scope":"NBA home-win forward research only","counts":counts,"models":models,
            "champion_001_modified":False,"bet_ready":False,
            "statistical_drift_certified":False,"automatic_retraining":False}
