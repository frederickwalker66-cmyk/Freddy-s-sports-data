"""NBA roster/transaction conflict holds, never a player clearance or model input.

The reviewed trade facts below are a deny-only safety overlay, not a live or
complete transaction feed. Add a subsequently confirmed transaction as a new
dated entry; never modify historical entries. Names may only cause a HOLD,
never assign a player ID. A transaction review manifest is an external
evidence claim, not proof of authentication by this program.
"""
from datetime import datetime, timezone
import re
import unicodedata
from urllib.parse import urlparse

MAX_TRANSACTION_REVIEW_AGE_SECONDS = 2 * 3600
TRADE_SOURCES = (
    "https://www.nba.com/warriors/news/warriors-acquire-anthony-davis",
    "https://www.nba.com/wizards/news/wizards-acquire-moses-moody-future-first-round-pick",
)
# Both team announcements were public by 23:02 UTC on Dec 31. IDs checked
# against NBA player pages. No claim of active availability on the new team.
CONFIRMED_MOVES = (
    ("203076", "Anthony Davis", "WAS", "GSW", "2026-12-31T23:02:00+00:00", TRADE_SOURCES),
    ("203110", "Draymond Green", "GSW", "WAS", "2026-12-31T23:02:00+00:00", TRADE_SOURCES),
    ("1630541", "Moses Moody", "GSW", "WAS", "2026-12-31T23:02:00+00:00", TRADE_SOURCES),
    ("204001", "Kristaps Porzingis", "GSW", "WAS", "2026-12-31T23:02:00+00:00", TRADE_SOURCES),
)
TEAM_ALIASES = {
    "WAS": {"was", "washington", "washington wizards", "was wizards", "wizards", "1610612764"},
    "GSW": {"gsw", "gs", "golden state", "golden state warriors", "gs warriors", "warriors", "1610612744"},
}


def utc(value):
    if not isinstance(value, str):
        raise ValueError("timestamp missing")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamp must be aware")
    return dt.astimezone(timezone.utc)


def name_key(value):
    if not isinstance(value, str):
        return ""
    if "," in value:
        last, first = value.split(",", 1)
        value = first + " " + last
    value = unicodedata.normalize("NFKD", value.casefold())
    return " ".join(re.sub(r"[^a-z0-9 ]", "", "".join(
        ch for ch in value if not unicodedata.combining(ch))).split())


def team_key(team):
    key = " ".join(str(team or "").casefold().split())
    for code, aliases in TEAM_ALIASES.items():
        if key in aliases:
            return code
    return key


def latest_known_move(name, official_id, as_of):
    if not isinstance(as_of, datetime) or as_of.tzinfo is None:
        return None
    eligible = [move for move in CONFIRMED_MOVES
                if (str(official_id or "") == move[0] or name_key(name) == name_key(move[1]))
                and utc(move[4]) <= as_of]
    if not eligible:
        return None
    return max(eligible, key=lambda m: utc(m[4]))


def known_move_conflict(name, team, official_id, as_of):
    """Negative evidence only; do not infer active status."""
    move = latest_known_move(name, official_id, as_of)
    if move and team_key(team) != move[3]:
        return {"status": "confirmed_transaction_roster_team_conflict_hold",
                "source_urls": list(move[5]), "publicly_announced_by_utc": move[4],
                "expected_team_candidate": move[3]}
    return None


def unresolved_departure_reason(*values):
    for value in values:
        if isinstance(value, str):
            normalized = " ".join(re.sub(r"[^a-z0-9]+", " ", value.casefold()).split())
            if re.search(r"\b(?:not with (?:the )?team|trade pending|pending trade|traded|trade|waived|released|signed elsewhere)\b", normalized):
                return True
    return False


def official_source(url):
    if not isinstance(url, str):
        return False
    try:
        p = urlparse(url)
        host = (p.hostname or "").lower()
        return p.scheme == "https" and not p.username and not p.password and (
            host == "nba.com" or host.endswith(".nba.com"))
    except ValueError:
        return False


def check_transaction_review(row, roster):
    """Require separately reviewed current transaction + roster evidence.

    The caller already validates manifest identity and availability. Missing
    or malformed evidence cannot be interpreted as 'no transactions'.
    """
    try:
        captured = utc(row.get("recorded_at"))
    except (TypeError, ValueError, OverflowError):
        return ["nba_transaction_capture_time_invalid"]
    move = latest_known_move(roster.get("player_name"), roster.get("official_player_id"), captured)
    conflict = known_move_conflict(roster.get("player_name"), roster.get("team"),
                                   roster.get("official_player_id"), captured)
    reasons = [conflict["status"]] if conflict else []
    review = roster.get("transaction_review")
    if not isinstance(review, dict):
        return reasons + ["nba_current_transaction_review_missing"]
    pid=roster.get("official_player_id")
    if (type(pid) not in (str, int) or not str(pid).isdecimal()
            or review.get("status") != "reviewed_no_unresolved_transactions"
            or review.get("source_scope") != "league_and_team_transactions"
            or str(review.get("official_player_id")) != str(roster.get("official_player_id"))
            or review.get("current_team") != roster.get("team")):
        reasons.append("nba_transaction_identity_or_status_unresolved")
    sources = [review.get("league_transaction_source_url"),
               review.get("team_transaction_source_url"),
               review.get("current_roster_source_url")]
    if not all(official_source(s) for s in sources) or len(set(str(s) for s in sources)) != 3:
        reasons.append("nba_transaction_independent_sources_missing")
    if not all(isinstance(review.get(k), str) and re.fullmatch(r"[0-9a-f]{64}", review[k])
               for k in ("league_transaction_sha256", "team_transaction_sha256", "current_roster_sha256")):
        reasons.append("nba_transaction_source_receipt_missing")
    try:
        reviewed = utc(review.get("reviewed_at_utc"))
        roster_verified = utc(roster.get("verified_at_utc"))
        for field in ("league_transaction_observed_at_utc", "team_transaction_observed_at_utc",
                      "current_roster_observed_at_utc"):
            observed = utc(review.get(field))
            if move and observed < utc(move[4]):
                reasons.append("nba_transaction_evidence_predates_confirmed_trade")
            if not observed <= reviewed <= captured or (
                captured - observed).total_seconds() > MAX_TRANSACTION_REVIEW_AGE_SECONDS:
                reasons.append("nba_transaction_review_stale_or_future")
        if not utc(review.get("current_roster_observed_at_utc")) <= roster_verified <= reviewed <= captured:
            reasons.append("nba_transaction_review_stale_or_future")
    except (TypeError, ValueError, OverflowError):
        reasons.append("nba_transaction_review_time_invalid")
    return sorted(set(reasons))
