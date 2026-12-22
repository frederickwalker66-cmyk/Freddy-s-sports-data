import copy
import unittest
from research.nba_independent_review_packet import packet, CHECKS


def fixture():
    f = {"all_original_source_and_official_scores_agree": True, "form_arithmetic_reproduced": True}
    return {"event_id": "100", "training_eligible": False, "external_reviewer_signed": False,
            "capture_utc": "2020-01-01T00:00:00Z", "event_start_utc": "2020-01-01T01:00:00Z",
            "pregame_artifact_id": "123", "line_sha256": "a"*64, "away": "Team A", "home": "Team B",
            "outcome": {"published_score": {"home": 100, "away": 90}, "matched": True,
                        "source": "https://www.nba.com/games?date=2020-01-01"},
            "features": {"away": dict(f), "home": dict(f)}, "github_signature_verified_in_prior_ci": True,
            "archive_receipt_matches": True, "direct_checkout_verified_quote_count": 0,
            "native_forecast_present": False}


class Tests(unittest.TestCase):
    def test_all_checks_blank_no_qualification(self):
        r = packet({"records": [fixture()]})
        self.assertEqual(r["independently_qualified_training_games"], 0)
        c = r["requests"][0]
        self.assertEqual(c["priority"], "01_reported_signed_source_complete")
        self.assertFalse(c["training_eligible"])
        self.assertEqual(c["reviewer_response"]["decision_by_check"], dict.fromkeys(CHECKS))
        self.assertFalse(r["trainer_invoked"])
    def test_priorities_and_digest(self):
        a, b, c = fixture(), fixture(), fixture()
        b["event_id"] = "101"; b["github_signature_verified_in_prior_ci"] = False
        c["event_id"] = "102"; c["features"]["home"]["form_arithmetic_reproduced"] = False
        r = packet({"records": [c,b,a]})
        self.assertEqual([x["event_id"] for x in r["requests"]], ["100","101","102"])
        self.assertNotEqual(r["requests"][0]["review_input_sha256"],r["requests"][1]["review_input_sha256"])
    def test_duplicate(self):
        with self.assertRaises(ValueError): packet({"records": [fixture(),fixture()]})
    def test_late_capture(self):
        a = fixture(); a["capture_utc"] = a["event_start_utc"]
        with self.assertRaises(ValueError): packet({"records": [a]})
    def test_untrusted_source(self):
        a = fixture(); a["outcome"]["source"] = "https://www.nba.com.example.org/game"
        with self.assertRaises(ValueError): packet({"records": [a]})
    def test_approval_not_minted(self):
        a = fixture(); a["training_eligible"] = True
        with self.assertRaises(ValueError): packet({"records": [a]})
    def test_fake_external_signoff_rejected(self):
        a = fixture(); a["external_reviewer_signed"] = True
        with self.assertRaises(ValueError): packet({"records": [a]})
    def test_bad_digest(self):
        a = fixture(); a["line_sha256"] = "invalid"
        with self.assertRaises(ValueError): packet({"records": [a]})
    def test_empty(self):
        self.assertEqual(packet({"records": []})["candidate_count"], 0)
    def test_does_not_mutate(self):
        a = fixture(); old = copy.deepcopy(a); packet({"records": [a]})
        self.assertEqual(a,old)


if __name__ == "__main__":
    unittest.main()
