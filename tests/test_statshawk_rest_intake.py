import unittest
from datetime import datetime, timezone, timedelta
from research.statshawk_cache import connect
from research.statshawk_rest_intake import route,run

class Response:
    headers={"X-Account-Quota-Remaining":"98"}
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def read(self,n): return b'{"data":{"items":[]},"meta":{}}'

class Opener:
    def __init__(self): self.calls=0
    def open(self,req,timeout):
        self.calls+=1
        assert req.full_url.startswith("https://api.statshawk.ai/v1/")
        assert req.get_header("X-api-key")=="test-key"
        return Response()

class StatsHawkRestTests(unittest.TestCase):
    def setUp(self):
        self.db=connect(":memory:")
        self.now=datetime.now(timezone.utc)
        self.request={"tool":"search_games","args":{"season":2026,"date":"2026-12-15"},
                      "missing_evidence":True,"units_remaining":1,
                      "quota_checked_at_utc":self.now.isoformat()}
        self.opener=Opener()
    def tearDown(self): self.db.close()
    def test_quota_and_explicit_permission(self):
        self.assertEqual(run(self.db,self.request,execute=True,key="test-key",now=self.now,opener=self.opener)["status"],"HOLD_QUOTA")
        self.assertEqual(run(self.db,self.request,now=self.now,opener=self.opener)["status"],"HOLD_EXECUTION_NOT_AUTHORIZED")
        self.assertEqual(self.opener.calls,0)
    def test_missing_key_stale_quota_and_cached_receipt(self):
        self.request["units_remaining"]=100
        self.assertEqual(run(self.db,self.request,execute=True,now=self.now)["status"],"HOLD_MISSING_SECRET")
        stale=dict(self.request,quota_checked_at_utc=(self.now-timedelta(minutes=6)).isoformat())
        self.assertEqual(run(self.db,stale,execute=True,key="test-key",now=self.now)["status"],"HOLD_QUOTA_UNVERIFIED")
        result=run(self.db,self.request,execute=True,key="test-key",now=self.now,opener=self.opener)
        self.assertEqual(result["status"],"CAPTURED_REVIEW_ONLY")
        self.assertFalse(result["training_eligible"])
        result=run(self.db,self.request,now=datetime.now(timezone.utc),opener=self.opener)
        self.assertEqual(result["status"],"CACHE_HIT")
        self.assertEqual(self.opener.calls,1)
    def test_allowlisted_routes(self):
        with self.assertRaises(ValueError):
            route("get_box_score",{"contest_id":"https://example.com"})
        with self.assertRaises(ValueError):
            route("get_odds_history",{"contest_id":"cst_abcdefghijk"})
        self.assertIn("/boxscore",route("get_box_score",{"contest_id":"cst_abcdefghijk"}))
