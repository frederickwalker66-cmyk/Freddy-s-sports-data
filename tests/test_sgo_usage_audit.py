import json
import tempfile
import unittest
from pathlib import Path
from research.sgo_usage_audit import audit


class UsageAuditTests(unittest.TestCase):
    def test_empty_archive_never_claims_quota(self):
        with tempfile.TemporaryDirectory() as d:
            r = audit(d)
            self.assertEqual(r["capture_count"], 0)
            self.assertIsNone(r["provider_billed_objects"])
            self.assertFalse(r["quota_certified"])

    def test_counts_observations_without_claiming_billing(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "sportsgameodds_dk_20261130T193500Z.summary.json").write_text(
                json.dumps({"pages": [{"events_returned": 5}], "quotes_recorded": 1023}))
            r = audit(d)
            self.assertEqual(r["total_events_returned"], 5)
            self.assertEqual(r["total_pages_requested"], 1)
            self.assertIsNone(r["provider_remaining_quota"])


if __name__ == "__main__":
    unittest.main()
