import unittest
from datetime import datetime, timedelta, timezone
from research.safe_auto_recovery import TARGET_PATHS, OBSERVE_ONLY, inspect_targets, plan, recover_reports, retry_failed_jobs, observe_capture_artifacts

NOW = datetime(2026, 11, 30, 18, tzinfo=timezone.utc)
NAME = "Freddy's Picks AI — Prediction Mode (native evidence only)"

def row(**kw):
    value = {"name": NAME, "id": 123, "head_branch": "main",
             "path": ".github/workflows/prediction-mode.yml", "event": "schedule",
             "created_at": (NOW - timedelta(minutes=5)).isoformat(),
             "status": "completed", "conclusion": "failure", "run_attempt": 1}
    value.update(kw)
    return value

READY = "Freddy's Picks AI operational readiness (research-only)"
ARTIFACT = "freddys-operational-readiness"


def report_run(**kw):
    v = row(name=READY, event="schedule", conclusion="success",
            path=".github/workflows/freddys-operational-readiness.yml",
            created_at=(NOW - timedelta(minutes=22)).isoformat(),
            updated_at=(NOW - timedelta(minutes=15)).isoformat())
    v.update(kw)
    return v


class ReportRecoveryTests(unittest.TestCase):
    def exercise(self, artifacts, *, current=None, dry=False, last=None):
        run = report_run()
        decisions = plan([run], NOW)
        calls = []
        def api(path, method="GET"):
            calls.append((path, method))
            if method == "POST":
                self.assertTrue(path.endswith("/123/rerun"))
            elif path.endswith("/123/artifacts?per_page=100"):
                if len(calls) > 1 and last is not None:
                    return last
                if isinstance(artifacts, Exception):
                    raise artifacts
                return artifacts
            else:
                self.assertTrue(path.endswith("/123"))
                return current if current is not None else run
        recover_reports(decisions, NOW, send=api, dry_run=dry)
        return decisions[0]["action"], [method for _, method in calls]

    def test_missing_mandatory_report_is_recreated_once(self):
        self.assertEqual(self.exercise({"total_count":0,"artifacts":[]}),
                         ("report_regeneration_requested_once", ["GET","GET","GET","POST"]))

    def test_attempt_two_is_never_retried(self):
        self.assertEqual(plan([report_run(run_attempt=2)], NOW)[0]["action"], "observe")
        action, calls = self.exercise({"total_count":0,"artifacts":[]}, current=report_run(run_attempt=2))
        self.assertEqual(action, "hold_report_run_changed")
        self.assertNotIn("POST", calls)

    def test_artifact_exists_even_if_model_on_hold_no_retry(self):
        artifact = {"total_count":1,"artifacts":[
            {"name":ARTIFACT,"expired":False,"size_in_bytes":256}]}
        self.assertEqual(self.exercise(artifact), ("observe_report_present", ["GET"]))
        self.assertEqual(self.exercise({"total_count":0,"artifacts":[]}, last=artifact),
                         ("observe_report_present", ["GET","GET","GET"]))

    def test_api_failure_and_partial_listing_fail_closed(self):
        for response in (TimeoutError(), {"total_count":101,"artifacts":[]}, None):
            with self.subTest(response=response):
                self.assertEqual(self.exercise(response), ("hold_report_recovery_error", ["GET"]))

    def test_no_dry_run_post_and_no_retry_expired_report(self):
        self.assertEqual(self.exercise({"total_count":0,"artifacts":[]}, dry=True),
                         ("dry_run_regenerate_report", ["GET","GET","GET"]))
        self.assertEqual(self.exercise({"total_count":1,"artifacts":[
            {"name":ARTIFACT,"expired":True,"size_in_bytes":256}]}),
                         ("hold_report_unusable", ["GET"]))

    def test_excludes_manual_and_young_and_wrong_workflow_paths(self):
        for kwargs in ({"event":"workflow_dispatch"},
                       {"updated_at":(NOW-timedelta(minutes=1)).isoformat()},
                       {"path":".github/workflows/unrelated.yml"}):
            decisions = plan([report_run(**kwargs)], NOW)
            self.assertEqual([r["action"] for r in decisions],
                             [] if "path" in kwargs else ["observe"])

    def test_does_not_rerun_collectors_for_missing_reports(self):
        run = report_run(name="Refresh official NBA and MLB source evidence",
                         path=".github/workflows/refresh-nba-mlb-evidence.yml")
        self.assertEqual(plan([run], NOW)[0]["action"], "observe")


class RecoveryTests(unittest.TestCase):
    def test_one_retry_for_fresh_failed_run(self):
        self.assertEqual(plan([row()], NOW)[0]["action"], "retry_failed_jobs_once")

    def test_no_repeat_after_attempt(self):
        self.assertEqual(plan([row(run_attempt=2)], NOW)[0]["action"], "observe")

    def test_no_retry_success(self):
        self.assertEqual(plan([row(conclusion="success")], NOW)[0]["action"], "observe")

    def test_no_retry_old_run(self):
        self.assertEqual(plan([row(created_at=(NOW - timedelta(days=1)).isoformat())], NOW)[0]["action"], "observe")

    def test_only_main_and_allowlist(self):
        self.assertEqual(plan([row(head_branch="other"), row(name="unknown")], NOW), [])

    def test_latest_per_workflow_only(self):
        self.assertEqual(len(plan([row(id=2), row(id=1)], NOW)), 1)

class TargetedRecoveryTests(unittest.TestCase):
    def test_direct_lookup_for_each_allowlisted_workflow(self):
        calls = []
        def api(path):
            calls.append(path)
            if "/prediction-mode.yml/" in path:
                return {"workflow_runs": [row()]}
            if "/v8-one-command.yml/" in path:
                raise TimeoutError()
            return {"workflow_runs": []}
        decisions = {item["workflow"]: item for item in inspect_targets(NOW, send=api)}
        self.assertEqual(len(calls), len(TARGET_PATHS))
        self.assertTrue(all(path.endswith("/runs?branch=main&per_page=1") for path in calls))
        self.assertEqual(decisions[NAME]["action"], "retry_failed_jobs_once")
        self.assertIn("hold_workflow_lookup_error", [d["action"] for d in decisions.values()])
        self.assertNotIn("option-b-nba-training", " ".join(calls))

    def test_wrong_path_and_pull_request_never_retried(self):
        self.assertEqual(plan([row(path=".github/workflows/unrelated.yml")], NOW), [])
        self.assertEqual(plan([row(event="pull_request")], NOW)[0]["action"], "observe")

    def test_recheck_then_retry_only_once_and_never_in_dry_run(self):
        for payload, dry, expected, methods in (
                (row(), False, "retry_requested", ["GET", "POST"]),
                (row(), True, "dry_run_retry", ["GET"]),
                (row(run_attempt=2), False, "hold_failed_run_changed", ["GET"]),
                (row(conclusion="success"), False, "hold_failed_run_changed", ["GET"]),
                (row(id=999), False, "hold_failed_run_changed", ["GET"])):
            with self.subTest(payload=payload, dry=dry):
                decisions = plan([row()], NOW)
                calls = []
                def api(path, method="GET"):
                    calls.append(method)
                    self.assertTrue(path.endswith("/123" if method == "GET" else "/123/rerun-failed-jobs"))
                    return payload
                retry_failed_jobs(decisions, NOW, dry_run=dry, send=api)
                self.assertEqual(decisions[0]["action"], expected)
                self.assertEqual(calls, methods)


class ExternalCollectorObserveTests(unittest.TestCase):
    def test_never_retry_external_collectors_even_on_failure(self):
        for name,(filename,_) in OBSERVE_ONLY.items():
            d=plan([row(name=name,path=".github/workflows/"+filename)],NOW)
            self.assertEqual(d[0]["action"],"observe_external_capture")
            def unexpected(*args,**kwargs): raise AssertionError("unexpected recovery request")
            recover_reports(d,NOW,dry_run=False,send=unexpected)
            retry_failed_jobs(d,NOW,dry_run=False,send=unexpected)
    def test_success_without_artifact_remains_hold_no_retry(self):
        for name,(filename,artifact) in OBSERVE_ONLY.items():
            for present in (True,False):
                d=plan([row(name=name,path=".github/workflows/"+filename,conclusion="success")],NOW)
                calls=[]
                def get(path,method="GET"):
                    calls.append(method)
                    return {"total_count":1,"artifacts":[{"name":artifact.format(id=123),"expired":False,"size_in_bytes":42}]} if present else {"total_count":0,"artifacts":[]}
                observe_capture_artifacts(d,send=get)
                recover_reports(d,NOW,dry_run=False,send=get)
                retry_failed_jobs(d,NOW,dry_run=False,send=get)
                self.assertEqual(calls,["GET"])
                self.assertEqual(d[0]["action"],"observe_external_artifact_present" if present else "hold_external_artifact_missing")

if __name__ == "__main__":
    unittest.main()
