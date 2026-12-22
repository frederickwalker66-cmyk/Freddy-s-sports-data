"""Prepare an independent reviewer worklist, never an approved training file.

Consumes the private source/outcome review report. The report's claims (including
signature verification flags) are observations, not independently authenticated
review decisions. Output intentionally cannot be consumed by the native trainer.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

MAX_BYTES = 15_000_000
MAX_ROWS = 5000
SHA256 = re.compile(r"[0-9a-f]{64}")
ID = re.compile(r"[0-9]{1,20}")
CHECKS = (
    "original_capture_signature_and_trusted_time",
    "independent_original_feature_publication_and_cutoff",
    "independent_final_outcome_adjudication",
    "exact_bookmaker_market_price_and_settlement",
)
SIDES = {"away", "home"}


def time(value):
    d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError("timezone required")
    return d


def identifier(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError("invalid event or artifact id")
    return value


def digest(value):
    if not isinstance(value, str) or not SHA256.fullmatch(value):
        raise ValueError("invalid sha256")
    return value


def official_source(value):
    if not isinstance(value, str):
        raise ValueError("missing primary-source link")
    u = urlsplit(value)
    if (u.scheme != "https" or u.hostname not in {"nba.com", "www.nba.com", "statsdmz.nba.com"}
            or u.username or u.password or u.port not in (None, 443)):
        raise ValueError("not a supported NBA primary source")
    return value


def packet(report):
    rows = report.get("records")
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError("invalid bounded records list")
    cards, seen = [], set()
    for row in rows:
        event = identifier(row["event_id"])
        if event in seen:
            raise ValueError("duplicate event id")
        seen.add(event)
        if row.get("training_eligible") is not False:
            raise ValueError("only explicitly unqualified research rows accepted")
        if row.get("external_reviewer_signed") is not False:
            raise ValueError("unexpected independent approval; review separately")
        if not time(row["capture_utc"]) < time(row["event_start_utc"]):
            raise ValueError("capture is not pregame")
        archive = identifier(row["pregame_artifact_id"])
        row_hash = digest(row["line_sha256"])
        teams = (row["away"], row["home"])
        if any(not isinstance(x, str) or not x.strip() for x in teams) or teams[0] == teams[1]:
            raise ValueError("ambiguous game identity")
        outcome = row["outcome"]
        score = outcome["published_score"]
        if (not isinstance(score, dict) or set(score) != SIDES
                or any(type(v) is not int or not 0 <= v <= 999 for v in score.values())
                or score["away"] == score["home"]):
            raise ValueError("invalid NBA final score")
        score_match = outcome["matched"] is True
        source = official_source(outcome["source"])
        forms = row["features"]
        if set(forms) != SIDES:
            raise ValueError("both team feature reviews required")
        complete = all(forms[s]["all_original_source_and_official_scores_agree"] is True
                       and forms[s]["form_arithmetic_reproduced"] is True
                       for s in SIDES)
        signed = row["github_signature_verified_in_prior_ci"] is True
        flags = {
            "capture_receipt_digest_reported_match": row["archive_receipt_matches"] is True,
            "previous_signature_check_reported": signed,
            "original_source_checks_reported_complete": complete,
            "official_score_agreement_reported": score_match,
            "authenticated_checkout_claimed": row.get("direct_checkout_verified_quote_count", 0) > 0,
            "native_forecast_reported_present": row.get("native_forecast_present") is True,
        }
        priority = ("01_reported_signed_source_complete" if signed and complete and score_match
                    else "02_source_complete" if complete and score_match
                    else "03_source_or_outcome_incomplete")
        # Bind the exact input review record and its pregame row. A matching hash
        # is a structural binding, not a source signature or external approval.
        input_digest = hashlib.sha256(json.dumps(row, sort_keys=True, separators=(",", ":"),
                                                 allow_nan=False).encode()).hexdigest()
        cards.append({
            "record_type": "nba_independent_reviewer_request_only",
            "priority": priority,
            "event_id": event,
            "away": teams[0], "home": teams[1],
            "start_utc": row["event_start_utc"], "capture_utc": row["capture_utc"],
            "pregame_artifact_id": archive, "pregame_line_sha256": row_hash,
            "review_input_sha256": input_digest,
            "official_final_source": source, "reported_final": score,
            "observations_not_attestations": flags,
            "reviewer_response": {
                "reviewer_identity": None, "reviewed_at_utc": None,
                "independent_evidence_links": [],
                "decision_by_check": {k: None for k in CHECKS},
                "signed_review_receipt": None,
            },
            "training_eligible": False,
            "bet_ready": False,
        })
    cards.sort(key=lambda r: (r["priority"], time(r["start_utc"]), r["event_id"]))
    counts = {p: sum(c["priority"] == p for c in cards) for p in (
        "01_reported_signed_source_complete", "02_source_complete", "03_source_or_outcome_incomplete")}
    return {
        "schema": "nba_independent_reviewer_packet_v1",
        "status": "HOLD_EXTERNAL_REVIEW",
        "candidate_count": len(cards), "by_priority": counts,
        "independently_qualified_training_games": 0, "independently_qualified_holdout_games": 0,
        "champion_001_modified": False, "trainer_invoked": False,
        "warning": "Requests only. Never share without authorization or turn responses into trainer input without separate source and reviewer authentication.",
        "requests": cards,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--review", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    a = p.parse_args(argv)
    if not a.review.is_file() or a.review.stat().st_size > MAX_BYTES:
        p.error("review input missing or oversized")
    result = packet(json.loads(a.review.read_text()))
    # Exclusive creation avoids accidental overwrite of evidence or trainer input.
    with a.output.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
        f.write("\n")
    print(json.dumps({k: v for k, v in result.items() if k != "requests"}))


if __name__ == "__main__":
    main()
