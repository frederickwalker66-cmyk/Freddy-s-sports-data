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


def plan(runs, now):
    """One recovery attempt at most, no code/deployment edits, no stale runs."""
    seen = set()
    decisions = []
    for run in runs:
        name = run.get("name")
        if name not in ALLOWED or name in seen or run.get("head_branch") != "main":
            continue
        seen.add(name)
        record = {"workflow": name, "run_id": run.get("id"), "action": "observe"}
        try:
            created = datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
            if (run.get("status") == "completed"
                    and run.get("conclusion") == "failure"
                    and run.get("run_attempt") == 1
                    and timedelta(0) <= now - created <= timedelta(hours=6)):
                record["action"] = "retry_failed_jobs_once"
        except (KeyError, TypeError, ValueError):
            record["action"] = "hold_invalid_metadata"
        decisions.append(record)
    return decisions


def main():
    now = datetime.now(timezone.utc)
    result = request("/repos/" + REPO + "/actions/runs?branch=main&per_page=100")
    decisions = plan(result.get("workflow_runs", []), now)
    dry_run = os.getenv("AUTO_RECOVERY_DRY_RUN", "false").lower() == "true"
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
