import unittest
from research.sharp_edge_decision_labels import classify, label_board


class DecisionLabelTests(unittest.TestCase):
    def test_unverified_take_becomes_hold(self):
        self.assertEqual(classify({"decision": "TAKE"})["decision"], "HOLD")

    def test_pass_stays_pass(self):
        self.assertEqual(classify({"decision": "PASS"})["decision"], "PASS")

    def test_self_asserted_flags_cannot_certify(self):
        row = {"decision": "TAKE", "certified": True, "authenticated_source": True,
               "native_champion_probability_verified": True, "positive_ev_verified": True}
        self.assertEqual(classify(row)["decision"], "HOLD")
        board = label_board([dict(row, verified_ev_percent=90, bet_ready=True)])
        self.assertFalse(board[0]["certified"])
        self.assertNotIn("verified_ev_percent", board[0])
        self.assertNotIn("bet_ready", board[0])

    def test_missing_any_certification_is_hold(self):
        row = {"decision": "TAKE", "certified": True, "authenticated_source": True,
               "native_champion_probability_verified": True, "positive_ev_verified": False}
        self.assertEqual(classify(row)["decision"], "HOLD")

    def test_board_has_explicit_labels(self):
        result = label_board([{"selection_id": "a"}, {"selection_id": "b", "decision": "PASS"}])
        self.assertEqual([r["decision"] for r in result], ["HOLD", "PASS"])
