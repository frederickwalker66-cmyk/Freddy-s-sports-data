"""Bounded, fail-closed recovery for existing GitHub Actions workflows."""
import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

ALLOWED = {
    "Freddy's Picks AI — Prediction Mode (native evidence only)",
    "Freddy's Picks AI operational readiness (research-only)",
    "Freddy's Picks AI V8 — One Command (phone + laptop)",
    "Refresh official NBA and MLB source evidence",
    "Freddy's Picks AI — Option B NBA Prediction Training",
}
# Only read-only workflows with a mandatory, predictable artifact can receive
# an entire-run recovery. No collectors, provider calls, or release workflows.
REPORT_RECOVERY = {
    "Freddy's Picks AI operational readiness (research-only)": (
        ".github/workflows/freddys-operational-readiness.yml", "freddys-operational-readiness"),
    "Challenger-001 daily isotonic research calibration": (
        ".github/workflows/challenger-isotonic-calibration.yml", "challenger-isotonic-research-{id}"),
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
        if ((name not in ALLOWED and name not in REPORT_RECOVERY)
                or name in seen or run.get("head_branch") != "main"):
            continue
        seen.add(name)
        record = {"workflow": name, "run_id": run.get("id"), "action": "observe"}
        try:
            created = datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
            if (name in ALLOWED and run.get("status") == "completed"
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


def main():
    now = datetime.now(timezone.utc)
    result = request("/repos/" + REPO + "/actions/runs?branch=main&per_page=100")
    decisions = plan(result.get("workflow_runs", []), now)
    dry_run = os.getenv("AUTO_RECOVERY_DRY_RUN", "false").lower() == "true"
    recover_reports(decisions, now, dry_run=dry_run)
    for item in decisions:
        if item["action"] == "retry_failed_jobs_once":
            if dry_run:
                item["action"] = "dry_run_retry"
                continue
            try:
                request("/repos/" + REPO + "/actions/runs/"
                        + str(item["run_id"]) + "/rerun-failed-jobs", method="POST")
                item["action"] = "retry_requested"
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
                item["action"] = "hold_retry_error"
                item["error_type"] = type(exc).__name__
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
