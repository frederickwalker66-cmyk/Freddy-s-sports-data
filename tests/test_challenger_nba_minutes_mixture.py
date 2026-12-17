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
