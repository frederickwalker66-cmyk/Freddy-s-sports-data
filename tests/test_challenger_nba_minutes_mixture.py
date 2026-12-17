import unittest
from challenger_nba_minutes_mixture import minutes_moments, projected_count_moments

class MinutesMixtureTests(unittest.TestCase):
    def setUp(self):
        self.f = dict(blowout_probability=.25, competitive_minutes=36,
                      blowout_minutes=20, competitive_minutes_variance=4,
                      blowout_minutes_variance=4)
    def test_reduction(self):
        self.assertEqual(minutes_moments(self.f), (32, 52))
        self.assertEqual(projected_count_moments(self.f, 1), (32, 84))
    def test_extremes(self):
        for p, expected in [(0, (36,4)), (1, (20,4))]:
            self.assertEqual(minutes_moments(dict(self.f, blowout_probability=p)), expected)
    def test_missing(self):
        del self.f["blowout_probability"]
        with self.assertRaises(ValueError):
            minutes_moments(self.f)
    def test_invalid(self):
        for changes in [dict(blowout_probability=1.1), dict(blowout_minutes=40),
                        dict(competitive_minutes_variance=-1),
                        dict(blowout_probability=float("nan")),
                        dict(blowout_minutes_variance=1000)]:
            with self.assertRaises(ValueError):
                minutes_moments(dict(self.f, **changes))
    def test_invalid_rate(self):
        with self.assertRaises(ValueError):
            projected_count_moments(self.f, -1)

    def test_simulation(self):
        from challenger_nba_minutes_mixture import simulate_count
        a = simulate_count(dict(self.f, blowout_probability=0), 1, 28.5, trials=4000)
        b = simulate_count(dict(self.f, blowout_probability=1), 1, 28.5, trials=4000)
        self.assertGreater(a["over_probability"], b["over_probability"])
        self.assertAlmostEqual(a["mean_count"], 36, delta=1)
        self.assertAlmostEqual(b["mean_count"], 20, delta=1)
        self.assertEqual(a, simulate_count(dict(self.f, blowout_probability=0), 1, 28.5, trials=4000))
        self.assertFalse(a["baseline_probability_replaced"])
    def test_zero_rate(self):
        from challenger_nba_minutes_mixture import simulate_count
        self.assertEqual(simulate_count(self.f, 0, .5, trials=100)["over_probability"], 0)
    def test_invalid_simulation(self):
        from challenger_nba_minutes_mixture import simulate_count
        for rate, line in [(6, .5), (1, 2), (1, -.5)]:
            with self.assertRaises(ValueError):
                simulate_count(self.f, rate, line, trials=100)

    def test_joint_simulation(self):
        from challenger_nba_minutes_mixture import simulate_pra
        rates = dict(points=.8, rebounds=.35, assists=.3)
        a = simulate_pra(dict(self.f, blowout_probability=0), rates, 40.5, trials=4000)
        b = simulate_pra(dict(self.f, blowout_probability=1), rates, 40.5, trials=4000)
        self.assertGreater(a["pra_over_probability"], b["pra_over_probability"])
        self.assertGreater(a["points_rebounds_assists_double_double_probability"],
                           b["points_rebounds_assists_double_double_probability"])
        self.assertFalse(a["residual_covariance_modeled"])
    def test_joint_zero_and_missing(self):
        from challenger_nba_minutes_mixture import simulate_pra
        a = simulate_pra(self.f, dict(points=0, rebounds=0, assists=0), .5, trials=100)
        self.assertEqual(a["pra_over_probability"], 0)
        self.assertEqual(a["points_rebounds_assists_double_double_probability"], 0)
        with self.assertRaises(ValueError):
            simulate_pra(self.f, dict(points=1), .5, trials=100)

    def test_comparison_evidence_gates(self):
        from challenger_market_probability import compare_minutes_mixture
        row = dict(event_id="e", person_id="p", contract="pra_over",
                   snapshot_utc="2026-01-01T12:00:00Z", start_utc="2026-01-01T19:00:00Z",
                   features={"minutes":36}, minutes_mixture=self.f,
                   minutes_mixture_evidence=dict(event_id="e",person_id="p",contract="pra_over",
                       independent_review=True,source_sha256="a"*64,as_of_utc="2026-01-01T11:00:00Z"))
        result = compare_minutes_mixture([row], [])
        self.assertEqual(result["train_rows"],1)
        self.assertEqual(result["status"],"HOLD")
        self.assertFalse(result["baseline_probability_replaced"])
        for change in ({"person_id":"other"},{"as_of_utc":"2026-01-01T20:00:00Z"},
                       {"independent_review":False},{"source_sha256":"invalid"}):
            bad = dict(row, minutes_mixture_evidence=dict(row["minutes_mixture_evidence"],**change))
            self.assertEqual(compare_minutes_mixture([bad],[])["train_rows"],0)
        self.assertEqual(compare_minutes_mixture([{}],[])["train_rows"],0)
