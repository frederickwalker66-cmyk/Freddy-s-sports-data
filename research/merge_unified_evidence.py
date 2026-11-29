"""Merge research inventories without promoting evidence."""
import argparse
import hashlib
import json
import sqlite3
from pathlib import Path

def merge(target, sources):
    target = Path(target).resolve()
    with sqlite3.connect(target) as db:
        db.execute("CREATE TABLE IF NOT EXISTS blobs (sha256 TEXT PRIMARY KEY, payload BLOB NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS receipts (archive_sha256 TEXT, member TEXT, blob_sha256 TEXT, archive_name TEXT, ingested_utc TEXT, status TEXT, PRIMARY KEY (archive_sha256, member, blob_sha256))")
        db.execute("BEGIN IMMEDIATE")
        for source in sources:
            source = Path(source).resolve(strict=True)
            if source == target:
                raise ValueError("source equals target")
            with sqlite3.connect(source.as_uri()+"?mode=ro", uri=True) as src:
                if src.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                    raise ValueError("invalid source database")
                for digest, payload in src.execute("SELECT sha256,payload FROM blobs"):
                    if hashlib.sha256(payload).hexdigest() != digest:
                        raise ValueError("invalid payload digest")
                    db.execute("INSERT OR IGNORE INTO blobs VALUES (?,?)", (digest,payload))
                for a,m,b,n,t,s in src.execute("SELECT archive_sha256,member,blob_sha256,archive_name,ingested_utc,status FROM receipts"):
                    if s != "QUARANTINED" or not db.execute("SELECT 1 FROM blobs WHERE sha256=?", (b,)).fetchone():
                        raise ValueError("invalid receipt")
                    db.execute("INSERT OR IGNORE INTO receipts VALUES (?,?,?,?,?,?)",(a,m,b,n,t,s))
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("invalid merged database")
        for digest,payload in db.execute("SELECT sha256,payload FROM blobs"):
            if hashlib.sha256(payload).hexdigest() != digest:
                raise ValueError("invalid target payload")
        if db.execute("SELECT count(*) FROM receipts r LEFT JOIN blobs b ON r.blob_sha256=b.sha256 WHERE b.sha256 IS NULL OR r.status != 'QUARANTINED'").fetchone()[0]:
            raise ValueError("invalid target receipts")
        return {"unique_blobs":db.execute("SELECT count(*) FROM blobs").fetchone()[0],
                "receipts":db.execute("SELECT count(*) FROM receipts").fetchone()[0],
                "qualified_training_records_created":0,"champion_001_modified":False}

if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--database",required=True)
    p.add_argument("sources",nargs="+")
    a=p.parse_args()
    print(json.dumps(merge(a.database,a.sources)))
