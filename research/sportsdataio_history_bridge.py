"""Research-only bridge: authenticated transport is not verified historical evidence.

SportsDataIO probe provides coverage/schema metadata, not full settled records.
Never turn that metadata into graded history or certify a market.
"""
from v8_verified_history_adapter import grade_verified_history

def grade_from_authenticated_history(provider_response, *, trusted_source_ids, **kwargs):
    """Require independent record-level attestation from the provider ingestion layer.

    Expected envelope fields must be independently produced by ingestion, not
    copied from a self-asserted provider payload. Refuse metadata-only probes.
    """
    if not isinstance(provider_response, dict):
        raise ValueError("missing_provider_envelope")
    if provider_response.get("provider") != "SportsDataIO":
        raise ValueError("wrong_provider")
    if provider_response.get("transport_authenticated") is not True:
        raise ValueError("transport_not_authenticated")
    if provider_response.get("record_provenance_verified") is not True:
        raise ValueError("record_provenance_unverified")
    if provider_response.get("historical_license_confirmed") is not True:
        raise ValueError("historical_license_unverified")
    rows = provider_response.get("settled_history_records")
    if not isinstance(rows, list) or not rows:
        raise ValueError("settled_history_records_missing")
    result = grade_verified_history(rows, trusted_source_ids, **kwargs)
    # An upstream boolean is not proof of source authenticity. Preserve HOLD.
    result["decision"] = "HOLD"
    result["certified"] = False
    result["historical_source_authenticated"] = False
    result["verification_note"] = "Upstream provenance assertion requires independent audit"
    return result
