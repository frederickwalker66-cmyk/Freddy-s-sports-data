import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
from v9_adaptive_drift import analyze_database

def rows(n, version="research-a"):
    start = datetime(2024,1,1,tzinfo=timezone.utc)
    return [{"id":str(i),"version":version,"p":.9 if i<500 else .1,
             "y":1,"start":start+timedelta(days=i),
             "date_et":(start+timedelta(days=i)).date().isoformat()} for i in range(n)]

class DriftTests(unittest.TestCase):
    def analyze(self, data):
        with patch("v9_adaptive_drift.load_original_pairs",return_value=(data,{"completed":len(data)})):
            return analyze_database("fixture")

    def test_insufficient(self):
        report=self.analyze(rows(599))
        self.assertEqual(report["models"][0]["status"],"HOLD_INSUFFICIENT_EVIDENCE")
        self.assertFalse(report["bet_ready"])

    def test_deterioration(self):
        report=self.analyze(rows(600))
        model=report["models"][0]
        self.assertEqual(model["baseline"]["n"],500)
        self.assertEqual(model["recent"]["n"],100)
        self.assertEqual(model["early_warning"]["n"],50)
        self.assertAlmostEqual(model["brier_delta"],.8)
        self.assertFalse(report["statistical_drift_certified"])
        self.assertFalse(report["champion_001_modified"])

    def test_statistical_deterioration(self):
        model=self.analyze(rows(600))["models"][0]
        self.assertEqual(model["statistical_assessment"]["status"],"EXPLORATORY_DETERIORATION")
        self.assertGreater(model["statistical_assessment"]["brier_delta_approximate_95pct_ci"][0],0)

    def test_no_deterioration(self):
        data=rows(600)
        for row in data:
            row["p"]=.9
        model=self.analyze(data)["models"][0]
        self.assertEqual(model["statistical_assessment"]["status"],"DETERIORATION_NOT_ESTABLISHED")

    def test_isolation(self):
        report=self.analyze(rows(300)+rows(300,"research-b"))
        self.assertEqual(len(report["models"]),2)
        self.assertTrue(all(m["status"]=="HOLD_INSUFFICIENT_EVIDENCE" for m in report["models"]))

    def test_same_day_boundary(self):
        data=rows(600)
        data[500]["date_et"]=data[499]["date_et"]
        self.assertEqual(self.analyze(data)["models"][0]["status"],"HOLD_INSUFFICIENT_EVIDENCE")

if __name__=="__main__":
    unittest.main()
