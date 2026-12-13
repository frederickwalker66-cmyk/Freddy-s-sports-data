"""Freddy's Picks AI safe phone control center (GitHub Actions, research only).

Metadata is operational evidence ONLY. A green GitHub job cannot authenticate
a source, create a calibrated prediction, or certify executable sportsbook odds.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess

REPO = "frederickwalker66-cmyk/Freddy-s-sports-data"
HOME = "https://github.com/" + REPO
WATCH = {
    "Offline code validation": "validate-data.yml",
    "Hourly source capture": "challenger-eight-sport-source-preflight.yml",
    "NBA live provider": "nba-live-connection.yml",
    "NBA public live scoreboard": "v8-nba-live-updates.yml",
    "SharpAPI multi-sport": "collect-sharpapi.yml",
    "SportsDataIO intake": "sportsdataio-research-intake.yml",
    "Prospective game capture": "challenger-prospective-pregame.yml",
    "V8 all-sports model readiness": "v8-elite-validation.yml",
    "NBA/NFL Sharp Edge and props": "v8-nfl-player-props-edge.yml",
    "V8 One Command (phone/laptop)": "v8-one-command.yml",
    "Persistent NBA forward grade ledger": "v8-durable-forward-ledger.yml",
    "NFL/NHL pregame research capture": "v8-nfl-nhl-forward.yml",
    "NFL/NHL durable forward grading": "v8-nfl-nhl-forward-grade-ledger.yml",
    "NBA official injury evidence": "challenger-nba-injury-source.yml",
    "Eight-sport last-5/last-10 source": "v8-season-to-date.yml",
    "Public web dashboard": "publish-dashboard.yml",
    "Outcome adjudication": "challenger-prospective-outcome-validation.yml",
    "Calibration research": "challenger-isotonic-calibration.yml",
    "Historical training": "challenger-multisport-training.yml",
    "V9 private voice offline checks": "v9-secure-voice-gateway-ci.yml",
    "V9 Zoom offline checks": "v9-video-conference-offline-ci.yml",
    "V9 pregame meeting": "v9-pregame-meeting.yml",
    "Source and branch backup": "export-github-source-backup.yml",
}
COMMANDS = {
    "status": (),
    "auto_maintenance": (),
    "all_free_diagnostics": ("validate-data.yml", "challenger-eight-sport-source-preflight.yml", "challenger-prospective-outcome-validation.yml"),
    # Research tasks are dispatched independently, NOT an atomic refresh.
    # Outcome completion triggers another calibration attempt; do not promote.
    "full_refresh_recalibrate": (
        "validate-data.yml",
        "challenger-eight-sport-source-preflight.yml",
        "challenger-prospective-pregame.yml",
        "challenger-prospective-outcome-validation.yml",
        "challenger-isotonic-calibration.yml",
        "challenger-multisport-training.yml",
        "v8-elite-validation.yml",
        "v8-nfl-player-props-edge.yml",
        # These are separate evidence and reporting lanes. Launching them
        # concurrently does not imply chronological completion or promotion.
        "v8-nfl-nhl-forward.yml",
        "v8-durable-forward-ledger.yml",
        "v8-nfl-nhl-forward-grade-ledger.yml",
        "v8-season-to-date.yml",
        "challenger-nba-injury-source.yml",
        "v8-one-command.yml",
    ),
    "public_eight_sport_scan": ("challenger-eight-sport-source-preflight.yml",),
    "code_tests": ("validate-data.yml",),
    "outcome_review": ("challenger-prospective-outcome-validation.yml",),
    "calibration_research": ("challenger-isotonic-calibration.yml",),
    "source_backup": ("export-github-source-backup.yml",),
    "nba_live_paid": ("nba-live-connection.yml",),
    "sportsdataio_paid": ("sportsdataio-research-intake.yml",),
}
PAID = {"nba_live_paid", "sportsdataio_paid"}

# Explicit free recovery targets. Never rewrite code, credentials, weights,
# or release thresholds. Job age is not provider data freshness.
AUTO_TARGETS = {
    "validate-data.yml": 7 * 24 * 60,
    "challenger-nba-injury-source.yml": 24 * 60,
    "v8-nba-live-updates.yml": 24 * 60,
    "v8-durable-forward-ledger.yml": 48 * 60,
    "v8-nfl-nhl-forward.yml": 48 * 60,
    "v8-nfl-nhl-forward-grade-ledger.yml": 48 * 60,
    "challenger-isotonic-calibration.yml": 48 * 60,
    "v8-season-to-date.yml": 48 * 60,
}
AUTO_MAX_DISPATCHES = 3
AUTO_COOLDOWN_MINUTES = 360

def plan_maintenance(payloads, now):
    """Recover stale/failed known free jobs. Repeated failure requires review."""
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("real_aware_timestamp_required")
    plan, eligible = [], []
    for index, (path, limit) in enumerate(AUTO_TARGETS.items()):
        payload = payloads.get(path, {})
        runs = payload.get("workflow_runs") if isinstance(payload, dict) else None
        row = {"workflow": path, "decision": "UNKNOWN_NO_RETRY"}
        plan.append(row)
        if not isinstance(payload, dict) or payload.get("error") or not isinstance(runs, list) or not runs:
            continue
        production = []
        malformed = False
        for run in runs:
            if not isinstance(run, dict):
                malformed = True
                break
            if run.get("event") == "pull_request" or run.get("head_branch") != "main":
                continue
            try:
                if type(run.get("id")) is not int:
                    raise ValueError("run id")
                t = datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
                if t.tzinfo is None or t > now:
                    raise ValueError("invalid run timestamp")
                production.append((t, run))
            except (KeyError, TypeError, AttributeError, ValueError):
                malformed = True
                break
        if malformed or not production:
            continue
        if any(run.get("status") != "completed" for _, run in production):
            row["decision"] = "ACTIVE_OR_UNKNOWN_RUN_SKIP"
            continue
        production.sort(key=lambda pair: (pair[0], pair[1]["id"]), reverse=True)
        t, recent = production[0]
        age = (now-t).total_seconds()/60
        row.update(last_run_id=recent["id"], age_minutes=round(age,1))
        conclusion = recent.get("conclusion")
        if conclusion == "success" and age <= limit:
            row["decision"] = "RECENT_SUCCESS_NO_RETRY"
            continue
        if conclusion not in ("success","failure","timed_out","cancelled"):
            continue
        if age < AUTO_COOLDOWN_MINUTES:
            row["decision"] = "COOLDOWN_SKIP"
            continue
        if conclusion != "success" and len(production) >= 2 and production[1][1].get("conclusion") in ("failure","timed_out","cancelled"):
            row["decision"] = "REPEATED_FAILURE_REVIEW_REQUIRED"
            continue
        row["decision"] = "ELIGIBLE_RECOVERY"
        eligible.append((0 if conclusion != "success" else 1, index, row))
    selected = []
    for _, _, row in sorted(eligible, key=lambda item: item[:2]):
        if len(selected) < AUTO_MAX_DISPATCHES:
            selected.append(row["workflow"])
            row["decision"] = "RECOVERY_DISPATCH_PLANNED"
        else:
            row["decision"] = "DEFERRED_CYCLE_BUDGET"
    return selected, plan


# Checks the latest workflow RUN, not the age of an underlying bookmaker quote.
# Limits exceed expected scheduled gaps plus GitHub's best-effort delays.
# Stale work is a dashboard warning, NEVER automatic paid data collection.
CADENCE_LIMITS_MINUTES = {
    "Hourly source capture": 150,
    "SharpAPI multi-sport": 24 * 60,
    "NBA/NFL Sharp Edge and props": 24 * 60,
    "Persistent NBA forward grade ledger": 48 * 60,
    "NFL/NHL pregame research capture": 48 * 60,
    "NFL/NHL durable forward grading": 48 * 60,
    "Eight-sport last-5/last-10 source": 48 * 60,
    "NBA official injury evidence": 24 * 60,
    "NBA public live scoreboard": 24 * 60,
    "Public web dashboard": 90,
}


def approve(command, paid_confirmed):
    if command not in COMMANDS or type(paid_confirmed) is not bool:
        raise ValueError("invalid_allowlisted_command_or_consent")
    if command in PAID and not paid_confirmed:
        raise ValueError("paid_API_requires_separate_explicit_checkbox")
    return COMMANDS[command]

def latest(payload):
    if not isinstance(payload, dict) or payload.get("error") is True:
        return {"status": "github_api_unknown", "run_id": None, "event": None, "url": None}
    if not isinstance(payload.get("workflow_runs"), list):
        return {"status": "malformed_response_unknown", "run_id": None, "event": None, "url": None}
    candidates = []
    for r in payload["workflow_runs"]:
        if not isinstance(r, dict) or r.get("event") == "pull_request":
            continue
        if r.get("head_branch") not in (None, "main") or type(r.get("id")) is not int:
            continue
        try:
            t = datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))
            if t.tzinfo is None: continue
        except (TypeError, KeyError, ValueError, AttributeError):
            continue
        candidates.append((t.astimezone(timezone.utc), r))
    if not candidates:
        return {"status": "no_recent_production_run", "run_id": None, "event": None, "url": None}
    t, r = max(candidates, key=lambda v: (v[0], v[1]["id"]))
    status = r.get("status")
    conclusion = r.get("conclusion")
    if status == "completed" and conclusion == "success":
        state = "job_success_not_model_certification"
    elif status == "completed" and conclusion == "skipped":
        state = "job_skipped"
    elif status == "completed":
        state = "job_failed_or_cancelled"
    elif status in ("queued", "in_progress", "pending", "waiting", "requested"):
        state = "job_pending_or_running"
    else:
        state = "job_status_unknown"
    return {"status": state, "run_id": r["id"], "event": r.get("event"),
            "created_at_utc": t.isoformat(), "url": f"{HOME}/actions/runs/{r['id']}"}

def compose(payloads, branch_protected, accepted, now):
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("real_aware_timestamp_required")
    if branch_protected not in (True, False, None):
        raise ValueError("branch_protection_must_be_bool_or_unknown")
    workflows = {}
    for display, path in WATCH.items():
        state = latest(payloads.get(path, {"error": True}))
        state["workflow_link"] = f"{HOME}/actions/workflows/{path}"
        # Do not misread a green 18-hour-old job as real-time odds coverage.
        # Even a recent job is not evidence its data/quotes are current.
        if display in CADENCE_LIMITS_MINUTES:
            state["operational_freshness"] = "UNKNOWN_NOT_A_DATA_COVERAGE_CLAIM"
            state["minutes_since_latest_run_start"] = None
            if isinstance(state.get("created_at_utc"), str):
                created = datetime.fromisoformat(state["created_at_utc"])
                minutes = (now.astimezone(timezone.utc) - created).total_seconds()/60
                if 0 <= minutes:
                    state["minutes_since_latest_run_start"] = round(minutes, 1)
                    if (state["status"] == "job_success_not_model_certification"
                            and minutes > CADENCE_LIMITS_MINUTES[display]):
                        state["operational_freshness"] = "STALE_LAST_COMPLETED_SUCCESSFUL_JOB"
                    elif state["status"] == "job_success_not_model_certification":
                        state["operational_freshness"] = "RECENT_JOB_NOT_SOURCE_VERIFICATION"
                    else:
                        state["operational_freshness"] = "NO_RECENT_COMPLETED_SUCCESS_CONFIRMED"
                else:
                    state["operational_freshness"] = "UNTRUSTED_FUTURE_RUN_TIMESTAMP"
        workflows[display] = state
    failed_workflows = sorted(name for name, state in workflows.items()
                              if state["status"] == "job_failed_or_cancelled")
    pending_workflows = sorted(name for name, state in workflows.items()
                               if state["status"] == "job_pending_or_running")
    unknown_workflows = sorted(name for name, state in workflows.items()
                               if state["status"] in ("github_api_unknown",
                                   "malformed_response_unknown",
                                   "no_recent_production_run", "job_status_unknown"))
    stale_workflows = sorted(name for name, state in workflows.items()
                             if state.get("operational_freshness") ==
                             "STALE_LAST_COMPLETED_SUCCESSFUL_JOB")
    return {
        "created_at_utc": now.astimezone(timezone.utc).isoformat(),
        "repository": REPO,
        "latest_failed_or_cancelled_workflows": failed_workflows,
        "unknown_workflows": unknown_workflows,
        "private_boardroom_live_access_verified": False,
        "zoom_live_readiness_verified": False,
        "latest_pending_or_running_workflows": pending_workflows,
        "stale_successful_workflows": stale_workflows,
        "latest_workflow_failure_count": len(failed_workflows),
        "branch_protected": branch_protected,
        "latest_runs": workflows,
        "requested_workflow_dispatches": accepted,
        "refresh_completion_confirmed": False,
        "independent_model_recalibration_certified": False,
        "model_release_status": "BLOCKED_NOT_CERTIFIED",
        "champion_001_modified": False,
        "champion_001_original_authenticated": False,
        "native_challenger_001_validated": False,
        "direct_draftkings_checkout_quotes_verified": 0,
        "certified_positive_ev_bets": 0,
        "automated_bets_placed": 0,
        "caution": "Successful GitHub jobs do not authenticate provider data, model training, sportsbook checkout prices or wagering edge.",
    }

def markdown(report):
    lines = [
        "# Freddy's Picks AI — Phone Command Center",
        "",
        f"Last refreshed (UTC): {report['created_at_utc']}",
        "",
        "**Champion-001 FROZEN | Challenger-001 UNVALIDATED | Certified bets: 0.**",
        f"Main branch protected: **{report['branch_protected'] if report['branch_protected'] is not None else 'UNKNOWN'}**",
        "",
        "| Subsystem | Latest result | Operational age | Link |",
        "|---|---|---|---|",
    ]
    stale = []
    for name, state in report["latest_runs"].items():
        link = state["url"] or state["workflow_link"]
        age = state.get("minutes_since_latest_run_start")
        freshness = state.get("operational_freshness")
        age_label = (f"{age:.0f} minutes — {freshness.replace('_', ' ').lower()}"
                     if age is not None and freshness else
                     (freshness.replace('_', ' ').lower() if freshness else "n/a"))
        lines.append(f"| {name} | {state['status'].replace('_', ' ')} | {age_label} | [View]({link}) |")
        if freshness == "STALE_LAST_COMPLETED_SUCCESSFUL_JOB":
            stale.append(name)
    if stale:
        lines.extend(["", "**Stale scheduled-job warning:** " + ", ".join(stale) +
                      ". GitHub jobs may be delayed; no automatic paid rerun attempted."])
    lines.append("**Job-run age is NOT quote freshness, independently verified odds, or calibrated model data.**")
    lines.extend(["", "## Operational problems (not betting performance)"])
    if report["latest_failed_or_cancelled_workflows"]:
        for name in report["latest_failed_or_cancelled_workflows"]:
            state=report["latest_runs"][name]
            lines.append(f"- FAILED/CANCELLED: [{name}]({state['url'] or state['workflow_link']})")
    else:
        lines.append("No completed failure in the latest observed runs. Unknown, stale and pending sources are NOT validated.")
    if report["latest_pending_or_running_workflows"]:
        lines.append("In progress or queued: " + ", ".join(report["latest_pending_or_running_workflows"]))
    if report["stale_successful_workflows"]:
        lines.append("Stale prior successful runs: " + ", ".join(report["stale_successful_workflows"]))
    if report["unknown_workflows"]:
        lines.append("Unknown or unobserved workflows: " + ", ".join(report["unknown_workflows"]))
    if "auto_maintenance_plan" in report:
        lines.extend(["", "## Controlled automatic recovery",
                      "At most three allowlisted free dispatches; repeated failures require review. No code rewrites or model promotion."])
        for row in report["auto_maintenance_plan"]:
            lines.append(f"- {row['workflow']}: {row['decision']}")
    lines.extend(["", "**Private boardroom:** offline checks do not verify Cloudflare Access, runtime secrets, or a live Zoom session. Live access remains unverified.", "", "## Commands requested", ""])
    if report["requested_workflow_dispatches"]:
        for item in report["requested_workflow_dispatches"]:
            lines.append(f"- {item['workflow']}: {'REQUEST ACCEPTED, job not yet verified' if item['accepted'] else 'DISPATCH FAILED'}")
    else:
        lines.append("Status-only view; no new data collection and no paid API usage.")
    if report["requested_workflow_dispatches"]:
        lines.extend([
            "",
            "**Dispatch acceptance is not refresh completion or successful calibration.**",
            "Review completed downstream outcomes and the later outcome-triggered recalibration separately.",
            "Original Champion-001 remains frozen. No paid bookmaker source collection or wagers requested.",
        ])
    lines.extend([
        "", "## Open from laptop or phone browser",
        f"- [Phone command center]({HOME}/actions/workflows/freddys-command-center.yml)",
        f"- [NBA live provider workflow]({HOME}/actions/workflows/nba-live-connection.yml) — paid requests require explicit confirmation.",
        f"- [Outstanding authenticated-model blockers]({HOME}/issues/41)",
        "", "A workflow run, source archive, market label or research direction is NOT a certified Champion/Challenger pick.",
        "GitHub's scheduled workflow starts may be delayed or missed.",
    ])
    return "\n".join(lines) + "\n"

def github_json(endpoint):
    p = subprocess.run(["gh", "api", endpoint], capture_output=True,
                       text=True, check=False, timeout=30)
    if p.returncode != 0:
        return {"error": True}
    try:
        return json.loads(p.stdout)
    except (ValueError, TypeError):
        return {"error": True}

def dispatch(path):
    if path not in WATCH.values():
        raise ValueError("workflow_target_not_allowlisted")
    r = subprocess.run(
        ["gh", "api", "--method", "POST",
         f"repos/{REPO}/actions/workflows/{path}/dispatches", "-f", "ref=main"],
        capture_output=True, text=True, check=False, timeout=30,
    )
    return {"workflow": path, "accepted": r.returncode == 0}

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--command", default="status", choices=tuple(COMMANDS))
    p.add_argument("--paid-confirmation", default="false")
    p.add_argument("--output-dir", default="mobile_status")
    args = p.parse_args(argv)
    try:
        targets = approve(args.command, args.paid_confirmation.lower() == "true")
    except ValueError as exc:
        p.error(str(exc))
    if not os.environ.get("GH_TOKEN"):
        p.error("GH_TOKEN_unavailable_no_dispatch")
    responses = {
        path: github_json(f"repos/{REPO}/actions/workflows/{path}/runs?per_page=15")
        for path in WATCH.values()
    }
    plan = []
    if args.command == "auto_maintenance":
        targets, plan = plan_maintenance(responses, datetime.now(timezone.utc))
    dispatches = [dispatch(path) for path in targets]
    raw_branch = github_json(f"repos/{REPO}/branches/main").get("protected")
    protected = raw_branch if type(raw_branch) is bool else None
    report = compose(responses, protected, dispatches, datetime.now(timezone.utc))
    if args.command == "auto_maintenance":
        report["auto_maintenance_plan"] = plan
        report["auto_maintenance_dispatch_limit"] = AUTO_MAX_DISPATCHES
        report["automatic_model_promotion"] = False
        report["automatic_code_rewrite"] = False
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "PHONE_DASHBOARD.json").write_text(json.dumps(report, indent=2, sort_keys=True)+"\n")
    view = markdown(report)
    (out / "PHONE_DASHBOARD.md").write_text(view, encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as handle:
            handle.write(view)
    print(json.dumps({"command": args.command, "dispatches": dispatches,
                      "model_release": report["model_release_status"]}, sort_keys=True))
    return 1 if any(not d["accepted"] for d in dispatches) else 0

if __name__ == "__main__":
    raise SystemExit(main())
