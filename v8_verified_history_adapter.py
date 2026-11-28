"""Fail-closed adapter for authenticated pregame records; research only.

Caller must supply verified provider records and a trusted set of source IDs.
This module does not authenticate a provider or fetch DraftKings checkout prices.
"""
from datetime import datetime, timezone
from v8_unified_hit_rate import historical, timestamp

REQUIRED = ("source_id", "game_id", "subject_id", "opponent_id", "season",
            "event_start_utc", "settled_utc", "final", "verified_at_utc")

def adapt_verified_history(records, trusted_source_ids, *, cutoff):
    """Return only validated historical rows; reject incomplete batches.

    The trusted IDs must be supplied by an independent authentication layer,
    not derived from record self-assertions.
    """
    if not isinstance(records, list) or not records:
        raise ValueError("missing_verified_history")
    if not isinstance(trusted_source_ids, (set, frozenset)) or not trusted_source_ids:
        raise ValueError("missing_trusted_provider_ids")
    end = timestamp(cutoff)
    now = datetime.now(timezone.utc)
    seen = set()
    validated = []
    for record in records:
        if not isinstance(record, dict) or any(record.get(k) is None for k in REQUIRED):
            raise ValueError("incomplete_provider_record")
        if record["source_id"] not in trusted_source_ids:
            raise ValueError("untrusted_provider_source")
        if record["final"] is not True:
            raise ValueError("unsettled_record")
        event = timestamp(record["event_start_utc"])
        settled = timestamp(record["settled_utc"])
        verified = timestamp(record["verified_at_utc"])
        if not event < settled < end or verified < settled or verified > now:
            raise ValueError("invalid_provider_chronology")
        key = (record["source_id"], record["game_id"], record["subject_id"])
        if key in seen:
            raise ValueError("duplicate_provider_record")
        seen.add(key)
        validated.append(dict(record))
    return validated

def grade_verified_history(records, trusted_source_ids, **kwargs):
    rows = adapt_verified_history(records, trusted_source_ids, cutoff=kwargs["cutoff"])
    result = historical(rows, **kwargs)
    result["historical_source_authenticated"] = True
    result["authentication_scope"] = "trusted_source_id_allowlist_only"
    result["decision"] = "HOLD"
    result["model_probability"] = None
    result["ev"] = None
    return result
