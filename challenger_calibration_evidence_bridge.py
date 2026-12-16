"""Fail-closed link of archived prospective Challenger research and published finals.

This creates only an UNQUALIFIED review queue. ESPN-published finals are not
independent settlement adjudication, and a forecast's SHA/flags do not prove
native model provenance. Untrained research baselines are never Challenger
model probabilities. The output is NEVER accepted calibration input, and this
module never changes Champion-001, generates bets, or promotes source flags.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import re
from urllib.parse import urlparse

from challenger_prospective_outcome_validation import norm, validate_snapshot

ALLOWED_MODEL = "challenger-001-nba-home-moneyline-v1"
ARCHIVED_FORECAST_NAME = "native_challenger_forecasts.jsonl"
LINKED_NAME = "linked_pregame_outcomes.jsonl"
BASELINE_SCORECARD_NAME = "research_shadow_scorecard.json"


def utc(value):
    if not isinstance(value, str):
        raise ValueError("missing timestamp")
    try:
        x = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("invalid timestamp") from exc
    if x.tzinfo is None:
        raise ValueError("timestamp must include timezone")
    return x.astimezone(timezone.utc)


def valid_linked(row, now):
    if not isinstance(row, dict) or row.get("league") != "nba":
        raise ValueError("not NBA linked outcome")
    if (row.get("status") != "linked_to_espn_published_final_only"
            or row.get("independent_league_outcome_verified") is not False
            or row.get("qualified_for_challenger_backtest") is not False
            or row.get("model_prediction_at_capture") is not None
            or row.get("bet_ready") is not False
            or row.get("champion_001_modified") is not False):
        raise ValueError("linkage not safely quarantined")
    event_id = str(row.get("espn_event_id", ""))
    final = row.get("published_outcome")
    if not event_id.isdigit() or not isinstance(final, dict):
        raise ValueError("missing event or published result")
    if final.get("result") not in ("home", "away"):
        raise ValueError("ambiguous or unsupported result")
    if "home" in final or "away" in final:
        h, a = final.get("home"), final.get("away")
        if (type(h) is not int or type(a) is not int or min(h,a) < 0 or h == a
                or (h > a) != (final["result"] == "home")):
            raise ValueError("score and winner disagree")
    src = urlparse(final.get("source_url") or "")
    if src.scheme != "https" or src.hostname != "site.api.espn.com":
        raise ValueError("published result source not ESPN")
    captured = utc(row.get("snapshot_completed_at_utc"))
    start = utc(row.get("event_start_utc"))
    observed = utc(final.get("published_retrieved_at_utc"))
    if not captured < start < observed <= now:
        raise ValueError("linked result chronology invalid")
    if not all(isinstance(row.get(k), str) and row[k].strip()
               for k in ("home_team", "away_team")):
        raise ValueError("incomplete team identity")
    return event_id, start, observed


def valid_native(row, now):
    # Only the existing real Challenger NBA probability-engine output format;
    # never the fixed-form research baseline or sportsbook implied probability.
    if not isinstance(row, dict) or row.get("stage") != "challenger_001_prospective_research_only":
        raise ValueError("not genuine Challenger forecast format")
    if (row.get("market") != "nba_moneyline"
            or row.get("selection") != "home"
            or row.get("model_version") != ALLOWED_MODEL
            or row.get("market_implied_probability_used_as_model") is not False
            or row.get("certified_prediction") is not False
            or row.get("qualified_for_shadow_ledger") is not False
            or row.get("bet_ready") is not False
            or row.get("champion_001_modified") is not False):
        raise ValueError("not eligible native research format")
    digest = row.get("model_sha256")
    if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        raise ValueError("missing model fingerprint")
    eid = row.get("event_id")
    if not isinstance(eid, str) or not eid.isdigit():
        raise ValueError("native event not crosswalked to ESPN event id")
    p = row.get("research_probability_home_win")
    if type(p) not in (int, float) or not math.isfinite(p) or not 0 < p < 1:
        raise ValueError("native research probability missing")
    snapshot = utc(row.get("snapshot_utc"))
    created = utc(row.get("scored_at_utc"))
    if snapshot > created or created > now:
        raise ValueError("native forecast timestamp invalid")
    return eid, snapshot, created, float(p)


def snapshot_digest(row):
    # Match the existing native recorder's canonical digest, not a new identity.
    return hashlib.sha256(json.dumps(
        row, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")).hexdigest()


def paired_moneyline(snap, forecast_time, captured):
    """Latest unambiguous same-update HOME/AWAY price pair known before scoring."""
    groups = {}
    for price in snap.get("odds_observations", []):
        if (not isinstance(price, dict) or price.get("odds_provider") != "sharpapi_rest"
                or price.get("market_type") != "moneyline" or price.get("line") is not None
                or price.get("player_id_research_only") is not None
                or price.get("direct_draftkings_checkout_verified") is not False):
            continue
        side, value = price.get("selection_type"), price.get("odds_american")
        event = price.get("odds_provider_event_id")
        if (side not in ("home", "away") or type(value) not in (int, float)
                or not math.isfinite(value) or abs(value) < 100
                or type(event) not in (str, int) or not str(event).strip()
                or norm(price.get("selection")) != norm(snap[f"{side}_team"])):
            continue
        try:
            quoted = utc(price.get("provider_updated_at_utc"))
            received = utc(price.get("received_at_utc"))
        except ValueError:
            continue
        if not (quoted <= received <= captured <= forecast_time
                and forecast_time - quoted <= timedelta(minutes=15)):
            continue
        sides = groups.setdefault((str(event), quoted), {})
        sides.setdefault(side, set()).add((value, received))
    if not groups or len({event for event, _ in groups}) != 1:
        return None
    # Do not fall back to an older pair if the latest observation is ambiguous.
    (event, quoted), sides = max(groups.items(), key=lambda item: item[0][1])
    if set(sides) != {"home", "away"} or any(len(x) != 1 for x in sides.values()):
        return None
    home, home_at = next(iter(sides["home"]))
    away, away_at = next(iter(sides["away"]))
    return {"provider": "sharpapi_rest", "provider_event_id": event,
            "provider_updated_at_utc": quoted.isoformat(),
            "received_at_utc": max(home_at, away_at).isoformat(),
            "home_american": home, "away_american": away,
            "direct_draftkings_checkout_verified": False}


def market_review(staged):
    """Paired Brier differences, clustered by UTC game day. Never training input."""
    from collections import defaultdict
    from random import Random

    def implied(odds):
        return (abs(odds) if odds < 0 else 100) / (100 + abs(odds))

    days = defaultdict(list)
    for row in staged:
        pair = row["archived_moneyline_quote_pair_research_only"]
        if not pair:
            continue
        h, a = implied(pair["home_american"]), implied(pair["away_american"])
        market = h / (h + a)
        p = row["native_forecast_value_claimed"]
        y = int(row["published_result_home_win_research_only"])
        day = utc(row["event_start_utc"]).date()
        days[day].append(((p-y)**2, (market-y)**2, p-y))

    summary = {"paired_games": sum(map(len, days.values())), "days": len(days),
               "source": "sharpapi_rest", "eligible_for_training": False}
    if not days:
        return summary

    def score(keys):
        rows = [row for key in keys for row in days[key]]
        model, market, bias = (sum(x)/len(rows) for x in zip(*rows))
        return {"games": len(rows), "model_brier": model, "market_brier": market,
                "model_minus_market": model-market, "mean_prediction_minus_result": bias}

    keys = sorted(days)
    summary["overall"] = score(keys)
    if len(keys) >= 30:
        summary["recent_15_days"] = score(keys[-15:])
        summary["previous_15_days"] = score(keys[-30:-15])
        # Resample observed game days, never fabricate outcomes.
        rng = Random(1)
        blocks = [(sum(x-y for x, y, _ in days[k]), len(days[k])) for k in keys]
        draws = []
        for _ in range(2000):
            gaps, sizes = zip(*rng.choices(blocks, k=len(blocks)))
            draws.append(sum(gaps)/sum(sizes))
        draws.sort()
        summary["exploratory_day_bootstrap_95pct_gap"] = [draws[49], draws[1949]]
    return summary


def stage_review_queue(linked_rows, native_rows, baseline_scorecard=None, as_of=None,
                       *, snapshots=()):
    """Link only format-valid research receipts; output ZERO calibration-qualified rows."""
    now = as_of or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("as_of requires timezone")
    now = now.astimezone(timezone.utc)
    rejected = Counter()
    archived = {}
    for row in snapshots:
        try:
            key, captured = validate_snapshot(row, now)
            if key[0] == "nba":
                archived[(key[1], snapshot_digest(row))] = (row, captured)
        except (AttributeError, ValueError, TypeError, KeyError, OverflowError):
            rejected["unusable_original_nba_snapshot"] += 1
    linked = {}
    def score_identity(row):
        f = row["published_outcome"]
        return (norm(row["home_team"]), norm(row["away_team"]), utc(row["event_start_utc"]),
                f["result"], f.get("home"), f.get("away"), f["source_url"])

    repeated_scores = 0
    for row in linked_rows:
        try:
            eid, start, observed = valid_linked(row, now)
            if eid in linked:
                previous = linked[eid]
                if (previous and "home" in row["published_outcome"]
                        and score_identity(previous[0]) == score_identity(row)):
                    # Re-downloads of one ESPN score are not independent sources.
                    repeated_scores += 1
                    if observed < previous[2]:
                        linked[eid] = (row, start, observed)
                    continue
                rejected["duplicate_linked_event"] += 1
                linked[eid] = None
            else:
                linked[eid] = (row, start, observed)
        except (ValueError, TypeError, KeyError, OverflowError):
            if isinstance(row, dict) and row.get("league") == "nba" and row.get("status") == "linked_to_espn_published_final_only":
                linked[str(row.get("espn_event_id"))] = None
            rejected["unverified_or_unusable_published_final"] += 1
    native = {}
    for row in native_rows:
        try:
            eid, snapshot, created, p = valid_native(row, now)
            if eid in native:
                rejected["duplicate_native_event"] += 1
                native[eid] = None
            else:
                native[eid] = (row, snapshot, created, p)
        except (ValueError, TypeError, KeyError, OverflowError):
            rejected["not_native_challenger_forecast_or_bad_receipt"] += 1
    staged = []
    price_linked = 0
    for event_id, record in sorted(native.items()):
        if record is None:
            continue
        if event_id not in linked or linked[event_id] is None:
            rejected["no_unambiguous_linked_published_final"] += 1
            continue
        forecast, snapshot, created, p = record
        game, start, observed = linked[event_id]
        if not (snapshot <= created < start and
                utc(game["snapshot_completed_at_utc"]) < start < observed):
            rejected["pregame_forecast_or_result_timing_mismatch"] += 1
            continue
        original_sha = forecast.get("source_snapshot_sha256")
        original = (archived.get((event_id, original_sha))
                    if isinstance(original_sha, str) else None)
        if original is None:
            rejected["missing_exact_original_forecast_snapshot"] += 1
            continue
        snap, captured = original
        if (not captured <= snapshot or utc(snap["event_start_utc"]) != start
                or any(norm(snap[k]) != norm(game[k]) for k in ("home_team", "away_team"))):
            rejected["original_snapshot_outcome_identity_or_time_mismatch"] += 1
            continue
        quote_pair = paired_moneyline(snap, created, captured)
        if quote_pair is None:
            rejected["no_fresh_unambiguous_original_moneyline_pair"] += 1
        else:
            price_linked += 1
        final = game["published_outcome"]
        # Intentionally NOT a calibrator input: provenance/settlement is only
        # research-stage and the external independent review is absent.
        staged.append({
            "record_type": "unverified_challenger_calibration_review_candidate",
            "league": "nba", "market_type": "moneyline",
            "selection_key": "home", "model_version": ALLOWED_MODEL,
            "event_id": event_id,
            "native_forecast_value_claimed": p,
            "native_forecast_version_fingerprint_unverified": forecast["model_sha256"],
            "original_snapshot_sha256_research_only": original_sha,
            "archived_moneyline_quote_pair_research_only": quote_pair,
            "prediction_timestamp_utc": created.isoformat(),
            "model_snapshot_timestamp_utc": snapshot.isoformat(),
            "event_start_utc": start.isoformat(),
            "published_final_retrieved_at_utc": observed.isoformat(),
            "published_result_home_win_research_only": final["result"] == "home",
            "published_result_source_url": final["source_url"],
            "independent_pregame_receipt_verified": False,
            "historical_pregame_features_verified": False,
            "model_output_before_event_verified": False,
            "independent_outcome_verified": False,
            "chronological_holdout": False,
            "model_training_excludes_holdout": False,
            "eligible_for_calibration": False,
            "independent_provenance_review_required": True,
            "qualified_for_challenger_backtest": False,
            "bet_ready": False, "champion_001_modified": False,
        })
    baseline_count = 0
    if isinstance(baseline_scorecard, dict) and baseline_scorecard.get("stage") == "untrained_challenger_shadow_baseline_descriptive_scorecard":
        value = baseline_scorecard.get("unique_valid_forecasts", 0)
        if type(value) is int and value >= 0:
            baseline_count = value
    status = ("blocked_no_archived_linked_finals" if not linked_rows
              else "blocked_no_native_challenger_forecasts" if not native_rows
              else "blocked_no_valid_native_forecast_outcome_links" if not staged
              else "research_review_only_external_authentication_required")
    report = {
        "stage": "challenger_native_calibration_evidence_bridge_research_only",
        "as_of_utc": now.isoformat(),
        "status": status,
        "linked_rows_seen": len(linked_rows),
        "consistent_repeated_score_observations": repeated_scores,
        "native_forecast_rows_seen": len(native_rows),
        "untrained_fixed_rule_forecasts_excluded": baseline_count,
        "unqualified_native_forecast_outcome_pairs_staged": len(staged),
        "native_forecast_quote_final_research_links": price_linked,
        "unverified_market_review": market_review(staged),
        "verified_direct_draftkings_checkout_prices": 0,
        "independently_qualified_calibration_rows": 0,
        "eligible_for_isotonic_fit": False,
        "review_flags_automatically_promoted": False,
        "calibration_evidence_file_created": False,
        "source_independently_adjudicated": False,
        "rejected": dict(sorted(rejected.items())),
        "certified_champion_001_predictions": 0,
        "certified_challenger_001_predictions": 0,
        "certified_positive_ev_bets": 0,
        "bet_ready_selections": 0,
        "automated_wagers_placed": 0,
        "champion_001_modified": False,
        "warning": (
            "ESPN-published finals are not independent league settlement adjudication. "
            "An archived model hash or format is not independent proof of model provenance. "
            "Untrained heuristic forecasts are excluded. Review queue is NEVER a training "
            "or calibration dataset; separately authenticated native predictions and outcomes "
            "are required before any recalibration."
        ),
    }
    return staged, report


def read_rows(folder, filename):
    paths = sorted(Path(folder).rglob(filename))
    if not paths:
        return []
    if len(paths) != 1:
        raise ValueError("ambiguous duplicate archive files: " + filename)
    path = paths[0]
    if filename.endswith(".jsonl"):
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip()]
    return json.loads(path.read_text(encoding="utf-8"))


def archive_rows(primary, extra, kind, filename):
    """Collapse identical copies across runs only. Retain conflicts for rejection."""
    rows = read_rows(Path(primary) / kind, filename)
    if not extra:
        return rows
    seen = {json.dumps(row, sort_keys=True) for row in rows}
    for folder in sorted((Path(extra) / kind).glob("*")):
        if not folder.is_dir() or not folder.name.isdecimal():
            continue
        batch = read_rows(folder, filename)
        keys = [json.dumps(row, sort_keys=True) for row in batch]
        rows.extend(row for row, key in zip(batch, keys) if key not in seen)
        seen.update(keys)
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--archive-root", default="calibration_sources")
    ap.add_argument("--output-dir", default="challenger_results/calibration_evidence")
    ap.add_argument("--extra-root")
    args = ap.parse_args(argv)
    linked = archive_rows(args.archive_root, args.extra_root, "outcomes", LINKED_NAME)
    native = archive_rows(args.archive_root, args.extra_root, "pregame", ARCHIVED_FORECAST_NAME)
    baseline = read_rows(args.archive_root, BASELINE_SCORECARD_NAME)
    snapshots = archive_rows(args.archive_root, args.extra_root, "pregame", "prospective_event_evidence.jsonl")
    staged, report = stage_review_queue(linked, native, baseline, snapshots=snapshots)
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "review_queue.jsonl").write_text(
        "".join(json.dumps(r, sort_keys=True) + "\n" for r in staged),
        encoding="utf-8")
    (out / "report.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n",
                                      encoding="utf-8")
    print(json.dumps({"stage": report["stage"], "status": report["status"],
                      "unqualified_review_pairs": len(staged),
                      "quote_forecast_final_research_links":
                          report["native_forecast_quote_final_research_links"],
                      "qualified_calibration_rows": 0}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
