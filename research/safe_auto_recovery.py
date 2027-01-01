"""Bounded, fail-closed recovery for existing GitHub Actions workflows."""
import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone

# Exact workflow identity is required; names alone aren't unique.
RETRY_PATHS = {
    "Freddy's Picks AI — Prediction Mode (native evidence only)": "prediction-mode.yml",
    "Freddy's Picks AI operational readiness (research-only)": "freddys-operational-readiness.yml",
    "Freddy's Picks AI V8 — One Command (phone + laptop)": "v8-one-command.yml",
    "Refresh official NBA and MLB source evidence": "refresh-nba-mlb-evidence.yml",
}
# Option B probes a metered provider, so never retry it automatically.
SAFE_EVENTS = {"schedule", "workflow_run", "push", "workflow_dispatch"}
# Only read-only workflows with a mandatory, predictable artifact can receive
# an entire-run recovery. No collectors, provider calls, or release workflows.
REPORT_RECOVERY = {
    "Freddy's Picks AI operational readiness (research-only)": (
        ".github/workflows/freddys-operational-readiness.yml", "freddys-operational-readiness"),
    "Challenger-001 daily isotonic research calibration": (
        ".github/workflows/challenger-isotonic-calibration.yml", "challenger-isotonic-research-{id}"),
}
# Inspect externally sourced evidence without ever rerunning a collector.
# A green workflow with no artifact is not a recovered data feed.
OBSERVE_ONLY = {
    "Collect SharpAPI DraftKings pregame odds": ("collect-sharpapi.yml", "sharpapi-pregame-{id}"),
    "Sharp Edge Pro — Bounded Live NBA Ingestion": ("sharp-edge-pro-live-ingestion.yml", "sharp-edge-pro-live-nba-research"),
}
TARGET_PATHS = {
    **RETRY_PATHS,
    **{name: filename for name, (filename, _) in OBSERVE_ONLY.items()},
    **{name: path.rsplit("/", 1)[1] for name, (path, _) in REPORT_RECOVERY.items()},
}
API = "https://api.github.com"
REPO = os.environ["GITHUB_REPOSITORY"]


def request(path, method="GET", token=None):
    url = API + path
    req = urllib.request.Request(
        url, method=method,
        headers={"Authorization": "Bearer " + (token or os.environ["GH_TOKEN"]),
                 "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28",
                 "User-Agent": "freddys-safe-auto-recovery"})
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.loads(response.read()) if method == "GET" else {}


def report_recovery_candidate(run, created, now):
    rule = REPORT_RECOVERY.get(run.get("name"))
    rid = run.get("id")
    if (rule is None or type(rid) is not int or rid <= 0 or run.get("path") != rule[0]
            or run.get("event") not in {"schedule", "workflow_run", "push"}
            or run.get("status") != "completed" or run.get("conclusion") != "success"
            or type(run.get("run_attempt")) is not int or run["run_attempt"] != 1
            or not timedelta(0) <= now - created <= timedelta(hours=6)):
        return None
    updated = datetime.fromisoformat(run["updated_at"].replace("Z", "+00:00"))
    # Give the artifact API time to catch up after upload.
    if timedelta(minutes=10) <= now - updated and created <= updated:
        return rule[1].format(id=rid)
    return None


def expected_report_state(response, expected):
    # A truncated response cannot prove an artifact is missing. Unknown metadata
    # remains a HOLD, and an expired/empty present artifact is not recreated here.
    if not isinstance(response, dict) or not isinstance(response.get("artifacts"), list):
        raise ValueError("invalid_artifacts_response")
    rows = response["artifacts"]
    if (type(response.get("total_count")) is not int or len(rows) != response["total_count"]
            or any(not isinstance(r, dict) or not isinstance(r.get("name"), str) for r in rows)):
        raise ValueError("incomplete_artifacts_response")
    matching = [r for r in rows if r["name"] == expected]
    if not matching:
        return "missing"
    if (len(matching) != 1 or matching[0].get("expired") is not False
            or type(matching[0].get("size_in_bytes")) is not int
            or matching[0]["size_in_bytes"] <= 0):
        return "unusable"
    return "present"


def plan(runs, now):
    """One recovery attempt at most, no code/deployment edits, no stale runs."""
    seen = set()
    decisions = []
    for run in runs:
        name = run.get("name")
        if (name not in TARGET_PATHS or name in seen or run.get("head_branch") != "main"
                or run.get("path") != ".github/workflows/" + TARGET_PATHS[name]):
            continue
        seen.add(name)
        record = {"workflow": name, "run_id": run.get("id"), "action": "observe"}
        try:
            created = datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
            if name in OBSERVE_ONLY:
                record.update(action="observe_external_capture", status=run.get("status"), conclusion=run.get("conclusion"), created_at=created.isoformat())
                if run.get("status")=="completed" and run.get("conclusion")=="success" and type(run.get("id")) is int and run["id"]>0:
                    record.update(action="inspect_external_capture_artifact",expected_artifact=OBSERVE_ONLY[name][1].format(id=run["id"]))
            elif (name in RETRY_PATHS and run.get("event") in SAFE_EVENTS
                    and run.get("status") == "completed"
                    and run.get("conclusion") == "failure"
                    and type(run.get("run_attempt")) is int and run.get("run_attempt") == 1
                    and type(run.get("id")) is int and run["id"] > 0
                    and timedelta(0) <= now - created <= timedelta(hours=6)):
                record["action"] = "retry_failed_jobs_once"
            else:
                expected = report_recovery_candidate(run, created, now)
                if expected:
                    record.update(action="inspect_required_report", expected_artifact=expected)
        except (AttributeError, KeyError, TypeError, ValueError):
            record["action"] = "hold_invalid_metadata"
        decisions.append(record)
    return decisions


def recover_reports(decisions, now, *, dry_run, send=request):
    api = "/repos/" + REPO + "/actions/runs/"
    for item in decisions:
        if item["action"] != "inspect_required_report":
            continue
        path = api + str(item["run_id"])
        expected = item["expected_artifact"]
        try:
            state = expected_report_state(send(path + "/artifacts?per_page=100"), expected)
            if state != "missing":
                item["action"] = "observe_report_present" if state == "present" else "hold_report_unusable"
                continue
            current = send(path)
            # Reconfirm attempt and eligibility immediately before the retry.
            eligible = plan([current], now)
            if (len(eligible) != 1 or eligible[0]["run_id"] != item["run_id"]
                    or eligible[0]["action"] != "inspect_required_report"
                    or eligible[0]["expected_artifact"] != expected):
                item["action"] = "hold_report_run_changed"
                continue
            # Close the late upload race without altering any repository content.
            state = expected_report_state(send(path + "/artifacts?per_page=100"), expected)
            if state != "missing":
                item["action"] = "observe_report_present" if state == "present" else "hold_report_unusable"
                continue
            if dry_run:
                item["action"] = "dry_run_regenerate_report"
                continue
            send(path + "/rerun", method="POST")
            item["action"] = "report_regeneration_requested_once"
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            item["action"] = "hold_report_recovery_error"
            item["error_type"] = type(exc).__name__


def inspect_targets(now, *, send=request):
    """Check the latest main run of every exact workflow, even in a busy repo."""
    decisions = []
    base = "/repos/" + REPO + "/actions/workflows/"
    for name, filename in TARGET_PATHS.items():
        record = {"workflow": name, "run_id": None}
        try:
            rows = send(base + filename + "/runs?branch=main&per_page=1")["workflow_runs"]
            if not isinstance(rows, list) or len(rows) > 1:
                raise ValueError("invalid_workflow_runs")
            if not rows:
                record["action"] = "observe_no_main_run"
            else:
                planned = plan(rows, now)
                if len(planned) == 1 and planned[0]["workflow"] == name:
                    record = planned[0]
                else:
                    record["action"] = "hold_workflow_identity_unverified"
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            record.update(action="hold_workflow_lookup_error", error_type=type(exc).__name__)
        decisions.append(record)
    return decisions


def retry_failed_jobs(decisions, now, *, dry_run, send=request):
    base = "/repos/" + REPO + "/actions/runs/"
    for item in decisions:
        if item["action"] != "retry_failed_jobs_once":
            continue
        path = base + str(item["run_id"])
        try:
            current = plan([send(path)], now)
            if (len(current) != 1 or current[0]["run_id"] != item["run_id"]
                    or current[0]["workflow"] != item["workflow"]
                    or current[0]["action"] != "retry_failed_jobs_once"):
                item["action"] = "hold_failed_run_changed"
            elif dry_run:
                item["action"] = "dry_run_retry"
            else:
                send(path + "/rerun-failed-jobs", method="POST")
                item["action"] = "retry_requested"
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            item.update(action="hold_retry_error", error_type=type(exc).__name__)


def observe_capture_artifacts(decisions, *, send=request):
    """Receipt metadata only. Keep metered collectors outside all retry paths."""
    base = "/repos/" + REPO + "/actions/runs/"
    for item in decisions:
        if item.get("action") != "inspect_external_capture_artifact":
            continue
        try:
            state = expected_report_state(send(base+str(item["run_id"])+"/artifacts?per_page=100"), item["expected_artifact"])
            item["action"] = "observe_external_artifact_present" if state=="present" else "hold_external_artifact_"+state
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            item.update(action="hold_external_artifact_lookup_error", error_type=type(exc).__name__)


def main():
    now = datetime.now(timezone.utc)
    decisions = inspect_targets(now)
    dry_run = os.getenv("AUTO_RECOVERY_DRY_RUN", "false").lower() == "true"
    observe_capture_artifacts(decisions)
    recover_reports(decisions, now, dry_run=dry_run)
    retry_failed_jobs(decisions, now, dry_run=dry_run)
    output = {"generated_utc": now.isoformat(), "mode": "safe_auto_recovery",
              "champion_001_modified": False, "certification_overridden": False,
              "decisions": decisions}
    os.makedirs("recovery_output", exist_ok=True)
    with open("recovery_output/health.json", "w") as file:
        json.dump(output, file, indent=2)
    print(json.dumps(output))
    summary = os.getenv("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as file:
            file.write("## Freddy's Safe Auto-Recovery\n\n")
            for item in decisions:
                file.write("- " + item["workflow"] + ": " + item["action"] + "\n")


if __name__ == "__main__":
    main()
