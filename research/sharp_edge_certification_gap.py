"""Explicit certification gap diagnostics for the universal Sharp Edge board.

No external requests, model substitution, or self-attested certification.
"""
from collections import Counter


REQUIRED_GATES = (
    "authenticated_sportsbook_quote",
    "verified_event_and_roster",
    "native_champion_001_probability",
    "independent_model_verification",
    "verified_positive_expected_value",
    "pregame_timestamp",
)


def assess(report):
    if not isinstance(report, dict):
        raise TypeError("report must be a dictionary")
    board = report.get("universal_sharp_edge_board") or {}
    rows = board.get("rows") or []
    if not isinstance(rows, list):
        raise TypeError("board rows must be a list")
    statuses = Counter(row.get("decision", "HOLD") for row in rows if isinstance(row, dict))
    readiness = report.get("sharp_edge_source_readiness") or {}
    authenticated = readiness.get("archive_market_receipts_authenticated") or 0
    return {
        "certification_status": "BLOCKED_UNTIL_INDEPENDENTLY_VERIFIED",
        "authenticated_market_receipts_in_this_run": authenticated,
        "native_champion_001_certified_forecasts_in_this_run": 0,
        "certified_takes_in_this_run": 0,
        "displayed_research_candidates": len(rows),
        "displayed_decisions": {"TAKE": 0, "HOLD": statuses["HOLD"], "PASS": statuses["PASS"]},
        "required_gates": [{"gate": gate, "status": "NOT_VERIFIED"} for gate in REQUIRED_GATES],
        "next_action": "Connect trusted, independently authenticated market and native-model receipts before TAKE can be issued",
        "no_self_attested_take": True,
    }


# Independent attestation adapter. The verifier secret must belong to a
# separate certification service; never generate or embed it in this repo.
import hashlib
import hmac
import json
import math
from datetime import datetime, timezone


def _timestamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timezone required")
    return dt.astimezone(timezone.utc)


def verify_independent_receipt(receipt, *, verification_key=None, now=None):
    """Fail-closed verification of externally signed, market-bound evidence.

    This verifies the envelope and required evidence. It does not itself
    establish the independence of the signing service or data provenance.
    """
    now = now or datetime.now(timezone.utc)
    failures = []
    if not isinstance(receipt, dict):
        return {"decision": "HOLD", "certified": False, "blockers": ["INVALID_RECEIPT"]}
    evidence = receipt.get("evidence")
    signature = receipt.get("signature_sha256")
    if not isinstance(evidence, dict):
        return {"decision": "HOLD", "certified": False, "blockers": ["MISSING_EVIDENCE"]}
    if not isinstance(verification_key, (bytes, str)) or len(verification_key) < 32:
        failures.append("INDEPENDENT_VERIFIER_NOT_CONFIGURED")
    elif not isinstance(signature, str) or len(signature) != 64:
        failures.append("MISSING_INDEPENDENT_SIGNATURE")
    else:
        key = verification_key.encode() if isinstance(verification_key, str) else verification_key
        payload = json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        expected = hmac.new(key, payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature.lower()):
            failures.append("INDEPENDENT_SIGNATURE_INVALID")
    required = ("event_id", "market_id", "selection_id", "sportsbook",
                "model_id", "model_artifact_sha256", "forecast_run_id",
                "quote_id", "quote_utc", "forecast_utc", "event_start_utc",
                "attested_at_utc", "independent_verifier_id")
    failures.extend("MISSING_" + k.upper() for k in required if not evidence.get(k))
    if evidence.get("model_id") != "Champion-001":
        failures.append("FROZEN_CHAMPION_MODEL_NOT_VERIFIED")
    artifact_hash = evidence.get("model_artifact_sha256")
    if not isinstance(artifact_hash, str) or len(artifact_hash) != 64 or any(c not in "0123456789abcdefABCDEF" for c in artifact_hash):
        failures.append("INVALID_MODEL_ARTIFACT_HASH")
    if evidence.get("sportsbook") != "DraftKings":
        failures.append("SPORTSBOOK_NOT_DRAFTKINGS")
    if evidence.get("independent_verifier_id") in (None, "", "prediction-mode", "self"):
        failures.append("INDEPENDENT_VERIFIER_ID_MISSING")
    for evidence_id in ("odds_source_receipt_id", "roster_source_receipt_id",
                        "native_inference_receipt_id", "calibration_report_id",
                        "shadow_validation_report_id", "independent_audit_id"):
        if not evidence.get(evidence_id):
            failures.append("MISSING_" + evidence_id.upper())
    for gate in ("quote_authenticated", "market_mapping_verified", "roster_injury_verified",
                 "native_model_execution_verified", "calibration_verified",
                 "shadow_validation_verified", "settlement_evidence_verified",
                 "independent_source_verified"):
        if evidence.get(gate) is not True:
            failures.append("UNVERIFIED_" + gate.upper())
    try:
        quote = _timestamp(evidence["quote_utc"])
        forecast = _timestamp(evidence["forecast_utc"])
        event = _timestamp(evidence["event_start_utc"])
        attested = _timestamp(evidence["attested_at_utc"])
        if not (quote <= attested <= now < event and forecast <= attested):
            failures.append("INVALID_PREGAME_ORDER")
        if (now - quote).total_seconds() > 120 or (now - attested).total_seconds() > 120:
            failures.append("STALE_EVIDENCE")
        if (event - now).total_seconds() < 600:
            failures.append("INSUFFICIENT_PREGAME_BUFFER")
    except (KeyError, ValueError, TypeError, OverflowError):
        failures.append("INVALID_TIMESTAMPS")
    probability = evidence.get("model_probability")
    odds = evidence.get("odds_american")
    if (type(probability) not in (int, float) or not math.isfinite(probability)
            or not 0 < probability < 1):
        failures.append("INVALID_NATIVE_PROBABILITY")
    if (type(odds) not in (int, float) or not math.isfinite(odds)
            or abs(odds) < 100):
        failures.append("INVALID_MARKET_ODDS")
    ev = None
    if "INVALID_NATIVE_PROBABILITY" not in failures and "INVALID_MARKET_ODDS" not in failures:
        decimal = 1 + (odds / 100 if odds > 0 else 100 / abs(odds))
        ev = probability * decimal - 1
        if ev <= 0:
            failures.append("NON_POSITIVE_EXPECTED_VALUE")
    return {"decision": "TAKE" if not failures else "HOLD",
            "certified": not failures, "blockers": failures,
            "verified_ev_percent": round(ev * 100, 3) if ev is not None and not failures else None,
            "event_id": evidence.get("event_id"), "market_id": evidence.get("market_id"),
            "selection_id": evidence.get("selection_id")}
