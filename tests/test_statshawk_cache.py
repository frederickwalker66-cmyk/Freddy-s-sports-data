import sqlite3
import unittest
from datetime import datetime, timezone, timedelta
from research.statshawk_cache import connect, store, lookup, plan, key

class StatsHawkCacheTests(unittest.TestCase):
    def setUp(self):
        self.db=connect(":memory:")
        self.now=datetime(2026,12,15,18,tzinfo=timezone.utc)
        self.args={"game_id":"test-only","books":["DraftKings"]}
        self.tool="get_odds_spot"

    def tearDown(self):
        self.db.close()

    def test_exact_cache_and_stale_archive(self):
        body=b'{"synthetic_fixture":true}'
        a=store(self.db,self.tool,self.args,body,self.now.isoformat(),self.now)
        b=store(self.db,self.tool,self.args,body,self.now.isoformat(),self.now)
        self.assertEqual(a,b)
        self.assertEqual(self.db.execute("SELECT count(*) FROM receipts").fetchone()[0],1)
        self.assertEqual(lookup(self.db,self.tool,self.args,self.now)["status"],"CACHE_HIT")
        self.assertEqual(lookup(self.db,self.tool,self.args,self.now+timedelta(minutes=6))["status"],"STALE_ARCHIVE")
        self.assertEqual(lookup(self.db,self.tool,{"game_id":"other"},self.now)["status"],"CACHE_MISS")
        self.assertFalse(a["training_eligible"])

    def test_quota_and_deduplication(self):
        req={"tool":self.tool,"args":self.args,"missing_evidence":True,"verified_max_units":2}
        r=plan(self.db,[req,req],1,now=self.now)
        self.assertEqual(len(r["requests"]),1)
        self.assertEqual(r["requests"][0]["decision"],"HOLD_QUOTA")
        self.assertEqual(r["provider_calls"],0)
        self.assertEqual(plan(self.db,[req],4,now=self.now)["unallocated_units"],1)
        self.assertEqual(plan(self.db,[dict(req,verified_max_units=None)],4,now=self.now)["requests"][0]["decision"],"HOLD_UNKNOWN_COST")
        self.assertEqual(plan(self.db,[dict(req,missing_evidence=False)],4,now=self.now)["requests"][0]["decision"],"SKIP_NOT_NEEDED")
        store(self.db,self.tool,self.args,b'{"fixture":1}',self.now.isoformat(),self.now)
        self.assertEqual(plan(self.db,[req],0,now=self.now)["requests"][0]["decision"],"REUSE")

    def test_reject_future_errors_and_secrets(self):
        with self.assertRaises(ValueError):
            store(self.db,self.tool,self.args,b'{"error":"quota"}',self.now.isoformat(),self.now)
        with self.assertRaises(ValueError):
            store(self.db,self.tool,self.args,b'{"fixture":1}',(self.now+timedelta(seconds=1)).isoformat(),self.now)
        with self.assertRaises(ValueError):
            key(self.tool,{"nested":{"api_key":"fixture"}})
        self.assertEqual(key(self.tool,{"a":1,"b":2}),key(self.tool,{"b":2,"a":1}))

    def test_detect_modified_bytes(self):
        store(self.db,self.tool,self.args,b'{"fixture":1}',self.now.isoformat(),self.now)
        self.db.execute("UPDATE receipts SET response=?", (b'{"fixture":2}',))
        with self.assertRaises(ValueError):
            lookup(self.db,self.tool,self.args,self.now)
