import unittest
from research.sharp_edge_certification_gap import assess, REQUIRED_GATES


class CertificationGapTests(unittest.TestCase):
    def test_empty_report_is_explicitly_blocked(self):
        result = assess({})
        self.assertEqual(result["certified_takes_in_this_run"], 0)
        self.assertEqual(len(result["required_gates"]), len(REQUIRED_GATES))

    def test_research_rows_cannot_self_certify(self):
        result = assess({"universal_sharp_edge_board": {
            "rows": [{"decision": "HOLD"}, {"decision": "PASS"}]},
            "sharp_edge_source_readiness": {"archive_market_receipts_authenticated": 0}})
        self.assertEqual(result["displayed_decisions"], {"TAKE": 0, "HOLD": 1, "PASS": 1})
        self.assertTrue(result["no_self_attested_take"])

    def test_reject_non_list_rows(self):
        with self.assertRaises(TypeError):
            assess({"universal_sharp_edge_board": {"rows": "invalid"}})

    def test_unsigned_receipt_never_certifies(self):
        from research.sharp_edge_certification_gap import verify_independent_receipt
        result = verify_independent_receipt({"evidence": {"model_probability": 0.65, "odds_american": -110}})
        self.assertEqual(result["decision"], "HOLD")
        self.assertFalse(result["certified"])
        self.assertIn("INDEPENDENT_VERIFIER_NOT_CONFIGURED", result["blockers"])

    def test_forged_signature_fails_closed(self):
        from research.sharp_edge_certification_gap import verify_independent_receipt
        result = verify_independent_receipt({"evidence": {"sportsbook": "DraftKings"},
                                             "signature_sha256": "0" * 64},
                                            verification_key="independent-test-key-with-32-plus-bytes")
        self.assertEqual(result["decision"], "HOLD")
        self.assertIn("INDEPENDENT_SIGNATURE_INVALID", result["blockers"])

    def test_valid_signature_does_not_bypass_missing_evidence(self):
        from research.sharp_edge_certification_gap import verify_independent_receipt
        import hashlib, hmac, json
        evidence = {"sportsbook": "DraftKings", "model_probability": 0.6, "odds_american": 110}
        sig = hmac.new(b"test-only", json.dumps(evidence, sort_keys=True,
                        separators=(",", ":"), allow_nan=False).encode(), hashlib.sha256).hexdigest()
        result = verify_independent_receipt({"evidence": evidence, "signature_sha256": sig},
                                            verification_key="test-only")
        self.assertEqual(result["decision"], "HOLD")
        self.assertIn("MISSING_EVENT_ID", result["blockers"])

    def test_short_signing_key_cannot_certify(self):
        from research.sharp_edge_certification_gap import verify_independent_receipt
        result = verify_independent_receipt({"evidence": {"model_id": "Champion-001"}},
                                            verification_key="short")
        self.assertEqual(result["decision"], "HOLD")
        self.assertIn("INDEPENDENT_VERIFIER_NOT_CONFIGURED", result["blockers"])

    def test_unpinned_model_and_missing_provenance_are_blocked(self):
        from research.sharp_edge_certification_gap import verify_independent_receipt
        result = verify_independent_receipt({"evidence": {"model_id": "Challenger-001",
                                    "model_artifact_sha256": "invalid"}})
        self.assertIn("FROZEN_CHAMPION_MODEL_NOT_VERIFIED", result["blockers"])
        self.assertIn("INVALID_MODEL_ARTIFACT_HASH", result["blockers"])
        self.assertIn("MISSING_ODDS_SOURCE_RECEIPT_ID", result["blockers"])
