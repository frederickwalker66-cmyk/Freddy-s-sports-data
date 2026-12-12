"""Synthetic dependence diagnostics, not real betting performance."""
import unittest
from challenger_joint_parlay_review import review_joint

SNAP="2026-12-11T22:00:00Z"
LEGS=[{"event_id":"target","contract_key":"A","research_probability":.8},
      {"event_id":"target","contract_key":"B","research_probability":.7}]

def history():
    return [dict(event_id=str(i),start_utc="2026-12-01T00:00:00Z",
                 outcome_verified_at_utc="2026-12-01T03:00:00Z",
                 independent_outcome_review=True,exact_contract_alignment_reviewed=True,
                 outcome_snapshot_sha256="a"*64,outcomes={"A":int(i<35),"B":int(i<35)})
            for i in range(50)]

class JointReviewTests(unittest.TestCase):
    def test_aligned_dependence(self):
        result=review_joint(LEGS,history(),SNAP)
        self.assertAlmostEqual(result["historical_joint_hit_rate"],.7)
        self.assertAlmostEqual(result["matched_vector_resample_rate"],.7,delta=.02)
        self.assertAlmostEqual(result["conditional_frechet_bounds"][0],.5)
        self.assertEqual(result["status"],"HOLD")
        self.assertIsNone(result["joint_probability"])
        self.assertFalse(result["bet_ready"])
    def test_insufficient_history(self):
        result=review_joint(LEGS,history()[:5],SNAP)
        self.assertEqual(result["blocker"],"insufficient_aligned_reviewed_joint_history")
        self.assertIsNone(result["joint_probability"])
    def test_duplicate_and_target_rejection(self):
        rows=history()
        rows[0]["event_id"]="target"
        with self.assertRaises(ValueError):
            review_joint(LEGS,rows,SNAP)
        with self.assertRaises(ValueError):
            review_joint([LEGS[0],LEGS[0]],[],SNAP)

    def test_leave_one_out_and_pairwise_dependence(self):
        rows=history()
        # 35 both win, 10 only A wins, 5 both lose.
        for i in range(35,45):
            rows[i]["outcomes"]["A"]=1
        out=review_joint(LEGS,rows,SNAP)
        self.assertAlmostEqual(out["historical_joint_hit_rate"],.7)
        self.assertEqual(out["leave_one_out"][0]["leg"],"B")
        self.assertEqual(out["leave_one_out"][0]["sole_failure_count"],10)
        self.assertAlmostEqual(out["leave_one_out"][0]["historical_rate_change"],.2)
        self.assertGreater(out["pairwise_binary_dependence"][0]["phi"],0)
        self.assertIsNone(out["replacement_ticket_ev"])
        self.assertTrue(out["repricing_required_for_any_leg_change"])

    def test_effective_boosted_quote_does_not_change_probability(self):
        quote=dict(sportsbook="DraftKings",event_id="target",
                   contract_keys=["B","A"],quote_sha256="b"*64,
                   combined_price_reviewed=True,settlement_terms_reviewed=True,
                   captured_at_utc="2026-12-11T21:55:00Z",
                   event_start_utc="2026-12-12T00:00:00Z",
                   american_odds=4350,price_kind="effective_boosted",
                   boost_eligibility_reviewed=True)
        out=review_joint(LEGS,history(),SNAP,quote=quote)
        self.assertAlmostEqual(out["ticket_quote"]["break_even"],1/44.5)
        self.assertFalse(out["ticket_quote"]["boost_changes_probability"])
        self.assertIsNone(out["joint_ev"])
        self.assertIsNone(out["joint_probability"])
        self.assertFalse(out["bet_ready"])
        for key,value in [("contract_keys",["A","A"]),
                          ("captured_at_utc","2026-12-11T21:00:00Z"),
                          ("boost_eligibility_reviewed",False),
                          ("sportsbook","Other"),
                          ("event_start_utc",SNAP)]:
            with self.subTest(key=key):
                invalid=dict(quote,**{key:value})
                self.assertEqual(review_joint(LEGS,history(),SNAP,quote=invalid)["ticket_quote"]["status"],"HOLD")

    def test_constant_leg_has_no_defined_phi(self):
        rows=history()
        for row in rows:
            row["outcomes"]["A"]=1
        out=review_joint(LEGS,rows,SNAP)
        self.assertIsNone(out["pairwise_binary_dependence"][0]["phi"])

if __name__=="__main__":
    unittest.main()
