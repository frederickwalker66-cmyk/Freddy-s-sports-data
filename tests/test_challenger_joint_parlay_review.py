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

if __name__=="__main__":
    unittest.main()
