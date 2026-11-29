"""Archive inventory only: never qualifies evidence or modifies models."""
import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
import zipfile

def ingest(db, archive):
    captured = datetime.now(timezone.utc).isoformat()
    archive_hash = hashlib.sha256(archive.read_bytes()).hexdigest()
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            if item.is_dir():
                continue
            raw = z.read(item)
            digest = hashlib.sha256(raw).hexdigest()
            db.execute("INSERT OR IGNORE INTO blobs VALUES (?, ?)", (digest, raw))
            db.execute("INSERT OR IGNORE INTO receipts VALUES (?, ?, ?, ?, ?, ?)",
                       (archive_hash, item.filename, digest, archive.name, captured, "QUARANTINED"))

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--database", required=True)
    p.add_argument("archives", nargs="+", type=Path)
    args = p.parse_args()
    with sqlite3.connect(args.database) as db:
        db.execute("CREATE TABLE IF NOT EXISTS blobs (sha256 TEXT PRIMARY KEY, payload BLOB NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS receipts (archive_sha256 TEXT, member TEXT, blob_sha256 TEXT, archive_name TEXT, ingested_utc TEXT, status TEXT, PRIMARY KEY (archive_sha256, member, blob_sha256))")
        for archive in args.archives:
            ingest(db, archive)
        print(json.dumps({"unique_blobs": db.execute("SELECT count(*) FROM blobs").fetchone()[0], "receipts": db.execute("SELECT count(*) FROM receipts").fetchone()[0], "qualified_training_records_created": 0, "champion_001_modified": False}))

if __name__ == "__main__":
    main()
