"""Challenger research forecast capture and later grading; no certification."""
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
import hashlib
import json
import math
from pathlib import Path

from challenger_prospective_outcome_validation import instant
from challenger_sportsdataio_ingestion_trust import reject_untrusted_quantitative_evidence
from challenger_probability_quality import diagnostics, implied

VERSION = "challenger_market_forward_review_v1"
IDENTITY = ("event_id", "selection_id", "market", "contract", "line", "person_id", "team_id")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                      allow_nan=False).encode()).hexdigest()


def valid_hash(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def identity(candidate):
    result = {k: candidate.get(k) for k in IDENTITY}
    for k in ("event_id", "selection_id", "market", "contract"):
        if not isinstance(result[k], str) or not result[k].strip():
            raise ValueError("missing exact selection identity")
    if result["market"] in ("player_prop", "player_combo") and not result["person_id"]:
        raise ValueError("missing player identity")
    if result["market"] == "spread" and not result["team_id"]:
        raise ValueError("missing spread team identity")
    if type(result["line"]) not in (int, float) or not math.isfinite(result["line"]) or result["line"] % 1 != .5:
        raise ValueError("half-point contract required")
    return result


def capture(model, candidate, directory):
    """Call the incumbent scorer with real clock, save first forecast per exact contract/model.
    Local exclusive creation is not external timestamp authentication or tamper proofing.
    """
    from challenger_market_probability import score_future_market
    now = datetime.now(timezone.utc)
    key = identity(candidate)
    if candidate.get("postgame_ticket") is not False:
        raise ValueError("postgame or unknown provenance")
    forecast = score_future_market(model, candidate, now=now)
    if (forecast.get("certified_prediction") is not False or forecast.get("bet_ready") is not False
            or forecast.get("champion_001_modified") is not False or forecast.get("wager_stake") != 0):
        raise ValueError("unsafe research output")
    p = forecast["research_probability"]
    if type(p) not in (int,float) or not math.isfinite(p) or not 0 <= p <= 1:
        raise ValueError("missing native research score")
    record = dict(version=VERSION, identity=key, model_sha256=forecast["model_sha256"],
                  scored_at_utc=forecast["scored_at_utc"], start_utc=candidate["start_utc"],
                  snapshot_utc=candidate["snapshot_utc"], odds_snapshot_utc=candidate["odds_snapshot_utc"],
                  feature_snapshot_sha256=candidate["feature_snapshot_sha256"],
                  odds_snapshot_sha256=candidate["odds_snapshot_sha256"],
                  american_odds=candidate["american_odds"], sportsbook="DraftKings",
                  unboosted_price_reviewed=candidate.get("unboosted_price_reviewed") is True,
                  research_probability=p, player_readiness=forecast.get("player_readiness"),
                  candidate_sha256=digest(candidate), wager_stake=0, bet_ready=False,
                  certified_prediction=False, qualified_for_training=False,
                  qualified_for_shadow_ledger=False, independently_authenticated=False,
                  champion_001_modified=False)
    record["record_sha256"] = digest(record)
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("unsafe archive")
    # Ignore provider selection-id aliases when forming the first-capture key.
    key_no_alias = {k:v for k,v in key.items() if k!="selection_id"}
    filename = digest([key_no_alias, record["model_sha256"]]) + ".json"
    with (root / filename).open("x", encoding="utf-8") as stream:
        json.dump(record, stream, sort_keys=True, indent=2, allow_nan=False)
        stream.write("\n")
    return record


def validate_record(row, now):
    if not isinstance(row, dict):
        raise ValueError("invalid record")
    check = dict(row)
    recorded_hash = check.pop("record_sha256", None)
    if not valid_hash(recorded_hash) or digest(check) != recorded_hash or row.get("version") != VERSION:
        raise ValueError("record integrity mismatch")
    if any(row.get(k) is not False for k in ("certified_prediction","bet_ready","qualified_for_training",
            "qualified_for_shadow_ledger","independently_authenticated","champion_001_modified")):
        raise ValueError("unsafe promotion")
    if row.get("wager_stake") != 0 or row.get("sportsbook") != "DraftKings":
        raise ValueError("unsafe price or stake")
    if identity(row["identity"]) != row["identity"]:
        raise ValueError("invalid identity")
    if not all(valid_hash(row.get(k)) for k in ("model_sha256","candidate_sha256","feature_snapshot_sha256","odds_snapshot_sha256")):
        raise ValueError("invalid digests")
    snap, scored, start, quote = (instant(row[k]) for k in ("snapshot_utc","scored_at_utc","start_utc","odds_snapshot_utc"))
    if not quote <= snap <= scored < start or scored > now or scored-quote > timedelta(minutes=15):
        raise ValueError("nonprospective or stale capture")
    p = row["research_probability"]
    if type(p) not in (int,float) or not math.isfinite(p) or not 0 <= p <= 1:
        raise ValueError("invalid probability")
    implied(row["american_odds"])
    return recorded_hash


def closing_price_review(valid, quotes, now):
    """Same-selection, same-line closing-price CLV; not a fair-value estimate.
    Closing attestations are research inputs, not independent authentication.
    """
    grouped = defaultdict(set)
    counts = Counter()
    for quote in quotes:
        try:
            reject_untrusted_quantitative_evidence(quote)
            h = quote["forecast_sha256"]
            row = valid[h]
            if (row.get("unboosted_price_reviewed") is not True
                    or quote.get("identity") != row["identity"] or quote.get("sportsbook") != "DraftKings"
                    or quote.get("closing_quote_reviewed") is not True
                    or quote.get("last_available_pregame_quote_reviewed") is not True
                    or quote.get("unboosted_price") is not True
                    or not valid_hash(quote.get("quote_sha256"))):
                raise ValueError("unreviewed or mismatched closing contract")
            captured = instant(quote["captured_at_utc"])
            start = instant(row["start_utc"])
            if not instant(row["scored_at_utc"]) <= captured < start <= now:
                raise ValueError("not a later pregame quote")
            if start - captured > timedelta(minutes=15):
                raise ValueError("closing quote too early")
            odds = quote["american_odds"]
            implied(odds)
            grouped[h].add((captured, odds))
        except (ValueError, KeyError, TypeError, OverflowError):
            counts["invalid_closing_quotes"] += 1
    buckets = defaultdict(list)
    for h, row in valid.items():
        matches = grouped[h]
        if not matches:
            counts["missing_closing_quote"] += 1
            continue
        # Multiple distinct purported final quotes are ambiguous.
        if len(matches) != 1:
            counts["conflicting_closing_quotes"] += 1
            continue
        _, odds = next(iter(matches))
        entry, close = implied(row["american_odds"]), implied(odds)
        buckets[(row["model_sha256"], row["identity"]["market"])].append(
            (close / entry - 1, close - entry))
        counts["review_attested_clv"] += 1
    return counts, buckets


def weekly_readiness(metrics, counts, *, now):
    """Report evidence status; never fit on the forward evaluation sample."""
    return dict(status="HOLD", review_as_of_utc=now.isoformat(),
                review_interval_days=7, minimum_independently_graded_predictions=500,
                independently_graded_predictions=0,
                review_attested_binary_results=counts.get("review_attested_graded",0),
                model_market_cohorts=len(metrics),
                independently_qualified_training_rows=0,
                blockers=["independent_forecast_timestamp_authentication_missing",
                          "independent_outcome_and_price_authentication_missing",
                          "separate_qualified_chronological_training_and_holdout_required"],
                forward_evaluation_used_for_fit=False, recalibration_executed=False,
                schedule_configured=False, champion_001_modified=False)


def grade(records, outcomes, *, now=None, closing_quotes=()):
    """Grade exact-contract review attestations; no automatic training or independent claims."""
    now = now or datetime.now(timezone.utc)
    valid, groups, seen = {}, defaultdict(list), set()
    counts = Counter()
    for row in records:
        try:
            reject_untrusted_quantitative_evidence(row)
            h = validate_record(row, now)
            key = digest([{k:v for k,v in row["identity"].items() if k!="selection_id"},row["model_sha256"]])
            if key in seen:
                raise ValueError("duplicate contract/model capture")
            seen.add(key)
            valid[h] = row
        except (ValueError, KeyError, TypeError, OverflowError):
            counts["invalid_or_duplicate_forecasts"] += 1
    for outcome in outcomes:
        try:
            reject_untrusted_quantitative_evidence(outcome)
            h = outcome["forecast_sha256"]
            if h not in valid or outcome.get("identity") != valid[h]["identity"]:
                raise ValueError("outcome identity mismatch")
            row = valid[h]
            if outcome.get("independent_outcome_review") is not True or outcome.get("exact_settlement_reviewed") is not True or not valid_hash(outcome.get("outcome_sha256")):
                raise ValueError("missing settlement review")
            if not instant(row["start_utc"]) < instant(outcome["outcome_verified_at_utc"]) <= now:
                raise ValueError("invalid result time")
            if outcome.get("result") not in ("win","loss","void","push"):
                raise ValueError("invalid outcome")
            groups[h].append(outcome["result"])
        except (ValueError, KeyError, TypeError, OverflowError):
            counts["invalid_outcomes"] += 1
    buckets = defaultdict(list)
    for h,row in valid.items():
        results = set(groups[h])
        if not results:
            counts["ungraded"] += 1
        elif len(results)!=1:
            counts["conflicting_outcomes"] += 1
        elif next(iter(results)) in ("void","push"):
            counts["void_or_push"] += 1
        else:
            y = int("win" in results)
            p = row["research_probability"]
            profit = (1/implied(row["american_odds"])-1) if y else -1
            buckets[(row["model_sha256"],row["identity"]["market"])].append((p,y,profit))
            counts["review_attested_graded"] += 1
    clv_counts, clv_buckets = closing_price_review(valid, closing_quotes, now)
    counts.update(clv_counts)
    metrics = []
    for (model, market), rows in sorted(buckets.items()):
        n = len(rows)
        metrics.append(dict(model_sha256=model, market=market, n=n,
                            hit_rate=sum(y for _,y,_ in rows)/n,
                            mean_forecast=sum(p for p,_,_ in rows)/n,
                            unit_stake_hypothetical_roi=sum(v for _,_,v in rows)/n,
                            calibration=diagnostics([(p,y) for p,y,_ in rows]),
                            closing_line_value=None))
    clv_metrics = []
    for (model, market), rows in sorted(clv_buckets.items()):
        n = len(rows)
        clv_metrics.append(dict(model_sha256=model, market=market, n=n,
                                mean_decimal_price_clv=sum(v for v,_ in rows)/n,
                                mean_raw_implied_probability_change=sum(v for _,v in rows)/n,
                                positive_clv_rate=sum(v>0 for v,_ in rows)/n))
    return dict(status="HOLD", counts=dict(counts), by_model_market=metrics,
                closing_price_review={"by_model_market":clv_metrics,
                    "method":"entry_decimal_divided_by_close_decimal_minus_one",
                    "same_line_only":True,"devigged":False,"independently_authenticated":False},
                weekly_recalibration_readiness=weekly_readiness(metrics,counts,now=now),
                valid_forecasts=len(valid), independently_authenticated_predictions=0,
                independently_graded_predictions=0, training_rows_released=0,
                recalibration_executed=False, bet_ready=False, champion_001_modified=False)
