from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import hashlib
import json
import unittest

from research.nba_vault_training_review import OFFICIAL, PRE, WORK, reconcile, RESEARCH_STATUS


class VaultReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Path(tmp.name)
        self.ident = {"home_team": "Boston Celtics", "away_team": "Orlando Magic"}
        self.start = "2026-12-10T20:00:00Z"
        self.capture = "2026-12-10T18:00:00Z"
        self.common = {"league":"nba","qualified_for_challenger_backtest":False,
                       "certified_prediction":False,"bet_ready":False,"champion_001_modified":False}

    def archive(self, type_, n, members):
        name = f"fpai-challenger-prospective-{type_}-{n}-a{n}.zip"
        path = self.vault/name
        with ZipFile(path,'w') as z:
            for k, v in members.items():
                z.writestr(k, "\n".join(json.dumps(r) for r in v))
        raw = path.read_bytes()
        return {"file":name, "source_run_id":n, "github_artifact_id":n,
                "bytes":len(raw), "sha256":hashlib.sha256(raw).hexdigest()}

    def pre(self, n=1, eid="100"):
        return self.archive("evidence", n, {PRE:[dict(self.common, **self.ident,
                 espn_schedule_event_id=eid,event_start_utc=self.start,
                 snapshot_completed_at_utc=self.capture,model_probability=None,
                 record_type="prospective_evidence_snapshot_research_only")]})

    def final(self, n=3, eid="100", home=121, capture=None):
        score = {"home":home,"away":109}
        return self.archive("outcome-validation", n, {WORK:[dict(self.common, **self.ident,
                  espn_event_id=eid, start_utc=self.start, published_score_only=score,
                  espn_published_final_seen_utc="2026-12-10T23:00:00Z",
                  original_snapshot_utc=capture or self.capture, training_eligible=False,
                  nba_score_second_source_status=RESEARCH_STATUS,
                  record_type="challenger_nba_independent_review_worklist_only")],
             OFFICIAL:[dict(self.ident,espn_research_event_id=eid,espn_published_score=score,
                    official_nba_score=score,training_row_qualified=False,official_nba_game_id="12345",
                    crosscheck_status=RESEARCH_STATUS)]})

    def test_deduplicates_and_never_qualifies(self):
        rows,r = reconcile(self.vault,[self.pre(),self.pre(2),self.final(),self.final(4)])
        self.assertEqual(r["unique_nba_events_seen"],1)
        self.assertFalse(rows[0]["training_eligible"])
        self.assertEqual(r["qualified_holdout_games"],0)
        self.assertEqual(rows[0]["review_status"],"exact_pregame_with_two_published_finals_research_only")
        self.assertEqual(len(rows[0]["missing_evidence"]),4)

    def test_detects_score_conflict(self):
        rows,_ = reconcile(self.vault,[self.pre(),self.final(),self.final(4,home=124)])
        self.assertIn("quarantined",rows[0]["review_status"])

    def test_detects_alias_ids(self):
        rows,_ = reconcile(self.vault,[self.pre(),self.pre(2,"101"),self.final(),self.final(4,"101")])
        self.assertEqual(len(rows),2)
        self.assertTrue(all("quarantined" in row["review_status"] for row in rows))

    def test_missing_exact_capture_is_reported(self):
        rows,_ = reconcile(self.vault,[self.pre(),self.final(capture="2026-12-10T17:00:00Z")])
        self.assertEqual(rows[0]["review_status"],"original_exact_pregame_snapshot_not_in_vault")

    def test_byte_mismatch_fails_closed(self):
        p = self.pre()
        (self.vault/p["file"]).write_bytes(b"x")
        with self.assertRaisesRegex(ValueError,"digest mismatch"):
            reconcile(self.vault,[p])
