"""Offline signed NBA evidence intake; REVIEW ONLY, never promotes training rows.

An externally authorized reviewer must hold the private signing key. The pinned
public-key fingerprint is provisioned separately by the operator, not by a
packet. Signature verification authenticates the review statement, not the
truth of the underlying publisher claims. No network, model fit, or betting.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import urlparse

from challenger_backtest import timestamp, validate_record
from challenger_nba_history_qualification import REQUIRED


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest_ok(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def strict_json(data):
    def unique_pairs(pairs):
        result = {}
        for k, v in pairs:
            if k in result:
                raise ValueError("duplicate_json_key")
            result[k] = v
        return result
    def reject_constant(value):
        raise ValueError("invalid_json_constant")
    return json.loads(data, object_pairs_hook=unique_pairs,
                      parse_constant=reject_constant)


def verify_signature(payload, signature, public_key, pinned_sha256):
    if not digest_ok(pinned_sha256) or sha(public_key) != pinned_sha256:
        raise ValueError("trusted_key_fingerprint_mismatch")
    if not signature or len(signature) > 8192 or len(public_key) > 16384:
        raise ValueError("invalid_signature_or_key_size")
    with tempfile.TemporaryDirectory() as root:
        root = Path(root)
        for name, data in (("message", payload), ("signature", signature),
                           ("key.pem", public_key)):
            (root / name).write_bytes(data)
        try:
            proc = subprocess.run(
                ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey",
                 str(root / "key.pem"), "-rawin", "-in", str(root / "message"),
                 "-sigfile", str(root / "signature")],
                capture_output=True, timeout=10, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError("signature_verifier_unavailable") from exc
        if proc.returncode != 0:
            raise ValueError("external_review_signature_invalid")


def review(candidate, payload, signature, public_key, pinned_sha256, evidence_dir,
           expected_reviewer, now=None):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("aware_clock_required")
    validate_record(candidate)
    if (candidate.get("record_type") != "challenger_nba_history_candidate_review_only"
            or candidate.get("league") != "nba"
            or candidate.get("selection_type") != "home"
            or candidate.get("qualified_for_challenger_backtest") is not False
            or candidate.get("eligible_to_train_probability_model") is not False
            or candidate.get("champion_001_modified") is not False):
        raise ValueError("expected_original_unqualified_nba_candidate")
    verify_signature(payload, signature, public_key, pinned_sha256)
    signed = strict_json(payload)
    if not isinstance(signed, dict) or signed.get("schema") != "nba-external-review-v1":
        raise ValueError("unexpected_review_schema")
    if (not isinstance(expected_reviewer, str) or not expected_reviewer.strip()
            or signed.get("reviewer_id") != expected_reviewer
            or signed.get("event_id") != candidate["event_id"]
            or signed.get("candidate_sha256") != sha(canonical(candidate))):
        raise ValueError("reviewer_or_candidate_binding_mismatch")
    reviewed = timestamp(signed.get("reviewed_at_utc"))
    if not timestamp(candidate["outcome_verified_at_utc"]) <= reviewed <= now:
        raise ValueError("invalid_review_time")
    claims = signed.get("evidence")
    if not isinstance(claims, dict) or set(claims) != set(REQUIRED):
        raise ValueError("missing_or_unknown_evidence_category")
    hashes = set()
    for key in REQUIRED:
        claim = claims[key]
        if not isinstance(claim, dict) or claim.get("decision") != "reviewed_pass":
            raise ValueError("unresolved_review_category:" + key)
        h = claim.get("artifact_sha256")
        url = claim.get("source_url")
        u = urlparse(url) if isinstance(url, str) else None
        if not digest_ok(h) or not u or u.scheme != "https" or not u.hostname:
            raise ValueError("invalid_evidence_reference:" + key)
        p = Path(evidence_dir) / h
        if not p.is_file() or p.is_symlink() or sha(p.read_bytes()) != h:
            raise ValueError("evidence_bytes_missing_or_mismatch:" + key)
        hashes.add(h)
    return {
        "record_type": "nba_signed_external_review_intake_only",
        "event_id": candidate["event_id"],
        "candidate_sha256": sha(canonical(candidate)),
        "review_payload_sha256": sha(payload),
        "reviewer_id": expected_reviewer,
        "trusted_key_sha256": pinned_sha256,
        "reviewed_at_utc": reviewed.isoformat(),
        "evidence_artifacts_checked": len(hashes),
        "signature_verified_against_operator_pinned_key": True,
        "external_authority_independently_confirmed_by_this_tool": False,
        "status": "signed_review_received_pending_independent_authority_confirmation",
        "qualified_for_challenger_backtest": False,
        "training_eligible": False,
        "certified_prediction": False,
        "bet_ready": False,
        "champion_001_modified": False,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("candidate", "payload", "signature", "public-key", "key-sha256",
                 "evidence-dir", "reviewer-id"):
        p.add_argument("--" + name, required=True)
    a = p.parse_args(argv)
    result = review(strict_json(Path(a.candidate).read_bytes()),
                    Path(a.payload).read_bytes(), Path(a.signature).read_bytes(),
                    Path(a.public_key).read_bytes(), a.key_sha256,
                    a.evidence_dir, a.reviewer_id)
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
