import unittest
from datetime import datetime, timedelta, timezone
from research.safe_auto_recovery import plan

NOW = datetime(2026, 11, 30, 18, tzinfo=timezone.utc)
NAME = "Freddy's Picks AI — Prediction Mode (native evidence only)"

def row(**kw):
    value = {"name": NAME, "id": 123, "head_branch": "main",
             "created_at": (NOW - timedelta(minutes=5)).isoformat(),
             "status": "completed", "conclusion": "failure", "run_attempt": 1}
    value.update(kw)
    return value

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

if __name__ == "__main__":
    unittest.main()
