"""Tests use ephemeral synthetic keys/evidence only, never real training rows."""
import json
from datetime import datetime, timezone
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from challenger_nba_signed_review_intake import canonical, review, sha, strict_json
from challenger_nba_history_qualification import REQUIRED


@unittest.skipUnless(shutil.which("openssl"), "OpenSSL required for signature tests")
class SignedReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519",
                        "-out", str(self.root / "private.pem")],
                       check=True, capture_output=True)
        subprocess.run(["openssl", "pkey", "-in", str(self.root / "private.pem"),
                        "-pubout", "-out", str(self.root / "public.pem")],
                       check=True, capture_output=True)
        self.key = (self.root / "public.pem").read_bytes()
        self.candidate = {
            "record_type": "challenger_nba_history_candidate_review_only",
            "event_id": "123", "league": "nba", "market_type": "moneyline",
            "selection_type": "home", "snapshot_utc": "2026-01-01T12:00:00Z",
            "features_asof_utc": "2026-01-01T11:00:00Z",
            "start_utc": "2026-01-01T20:00:00Z",
            "outcome_verified_at_utc": "2026-01-02T00:00:00Z",
            "event_source_url": "https://example.com/event",
            "outcome_source_url": "https://example.com/outcome",
            "feature_source_url": "https://example.com/features",
            "outcome": 1, "features": {"pregame_home_prior_win_rate": 0.5},
            "qualified_for_challenger_backtest": False,
            "eligible_to_train_probability_model": False,
            "champion_001_modified": False,
        }
        self.packet = {
            "schema": "nba-external-review-v1", "reviewer_id": "synthetic-test",
            "event_id": "123", "candidate_sha256": sha(canonical(self.candidate)),
            "reviewed_at_utc": "2026-01-03T00:00:00Z", "evidence": {},
        }
        for category in REQUIRED:
            evidence = ("synthetic " + category).encode()
            h = sha(evidence)
            (self.root / h).write_bytes(evidence)
            self.packet["evidence"][category] = {
                "decision": "reviewed_pass", "artifact_sha256": h,
                "source_url": "https://example.com/evidence",
            }

    def sign(self, data):
        (self.root / "message").write_bytes(data)
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey",
                        str(self.root / "private.pem"), "-rawin", "-in",
                        str(self.root / "message"), "-out",
                        str(self.root / "signature")],
                       check=True, capture_output=True)
        return (self.root / "signature").read_bytes()

    def run_review(self, data=None, sig=None, pin=None):
        if data is None:
            data = canonical(self.packet)
        if sig is None:
            sig = self.sign(data)
        return review(self.candidate, data, sig, self.key,
                      sha(self.key) if pin is None else pin, self.root,
                      "synthetic-test", datetime(2026, 1, 4, tzinfo=timezone.utc))

    def test_valid_review_still_not_training(self):
        result = self.run_review()
        self.assertTrue(result["signature_verified_against_operator_pinned_key"])
        self.assertFalse(result["training_eligible"])
        self.assertFalse(result["qualified_for_challenger_backtest"])
        self.assertFalse(result["champion_001_modified"])

    def test_wrong_pin(self):
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            self.run_review(pin="0" * 64)

    def test_changed_signed_payload(self):
        data = canonical(self.packet)
        sig = self.sign(data)
        with self.assertRaisesRegex(ValueError, "signature_invalid"):
            self.run_review(data=data + b" ", sig=sig)

    def test_candidate_binding(self):
        self.candidate["outcome"] = 0
        with self.assertRaisesRegex(ValueError, "binding"):
            self.run_review()

    def test_missing_evidence(self):
        self.packet["evidence"].pop(REQUIRED[0])
        with self.assertRaisesRegex(ValueError, "evidence_category"):
            self.run_review()

    def test_tampered_evidence(self):
        h = self.packet["evidence"][REQUIRED[0]]["artifact_sha256"]
        (self.root / h).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "bytes_missing_or_mismatch"):
            self.run_review()

    def test_future_review(self):
        self.packet["reviewed_at_utc"] = "2026-01-05T00:00:00Z"
        with self.assertRaisesRegex(ValueError, "review_time"):
            self.run_review()

    def test_wrong_reviewer(self):
        self.packet["reviewer_id"] = "untrusted"
        with self.assertRaisesRegex(ValueError, "binding"):
            self.run_review()

    def test_duplicate_json_key(self):
        with self.assertRaisesRegex(ValueError, "duplicate_json_key"):
            strict_json(b'{"event_id":"1","event_id":"2"}')


if __name__ == "__main__":
    unittest.main()
