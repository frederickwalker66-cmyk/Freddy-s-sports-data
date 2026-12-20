"""Opt-in, pregame NBA venue and schedule proxies for Challenger-001.

Venue-to-venue distance is not an observed team itinerary. No fixed home-court
boost, updated odds, postgame inputs, or independent certification is implied.
"""
import math
from datetime import timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from challenger_nba_matchup_context import evidence, number, require
from challenger_prospective_outcome_validation import instant

VERSION = "nba_rest_defense_venue_travel_v3"
LOOKBACK = timedelta(days=14)


def played_at(block, cutoff, event_id, venues):
    evidence(block, cutoff)
    require(block.get("event_id") == event_id, "venue event mismatch")
    home, away, neutral = (block.get(k) for k in
                           ("home_team_id", "away_team_id", "neutral_site"))
    require(all(isinstance(t, str) and t for t in (home, away)) and home != away
            and type(neutral) is bool, "missing or invalid site designation")
    key = block.get("venue_id")
    require(isinstance(key, str) and key, "missing venue ID")
    lat = number(block.get("latitude"), -90, 90)
    lon = number(block.get("longitude"), -180, 180)
    zone = block.get("timezone")
    require(isinstance(zone, str) and zone, "missing venue timezone")
    try:
        tz = ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("invalid venue timezone") from exc
    loc = (lat, lon, zone)
    require(venues.setdefault(key, loc) == loc, "conflicting venue metadata")
    return home, away, neutral, (lat, lon, tz)


def distance_miles(a, b):
    lat1, lat2 = math.radians(a[0]), math.radians(b[0])
    dlat, dlon = lat2 - lat1, math.radians(b[1] - a[1])
    h = math.sin(dlat / 2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin(dlon / 2)**2
    return 3958.76 * 2 * math.asin(math.sqrt(min(1, max(0, h))))


def derive_travel_features(row):
    """Require venue evidence for the target and for both teams' prior games.

    Call after base matchup validation. The streak is bounded to the reviewed
    14-day schedule and counts prior consecutive true-away appearances.
    Neutral sites interrupt a true-away streak and never count as true home.
    """
    require(row.get("context_version") == VERSION, "unsupported travel schema")
    snapshot, start = instant(row["snapshot_utc"]), instant(row["start_utc"])
    context = row["matchup_context"]
    target = context.get("target_venue")
    require(isinstance(target, dict), "missing reviewed target venue")
    venues = {}
    home, away, neutral, current = played_at(target, snapshot, row["event_id"], venues)
    require((home, away) == (row["home_team_id"], row["away_team_id"]),
            "target site teams mismatch")
    out = {"ctx_travel_neutral_site": int(neutral)}
    prior_sites = {}
    for side, team, name in (("home", home, "team"), ("away", away, "opponent")):
        sched = context[name]
        cutoff = instant(sched["as_of_utc"])
        ordered = sorted(sched["prior_games"], key=lambda g: instant(g["start_utc"]), reverse=True)
        recent = [g for g in ordered if start - LOOKBACK <= instant(g["start_utc"])]
        require(recent, "missing last venue within reviewed travel window")
        require(len({instant(g["start_utc"]) for g in recent}) == len(recent),
                "overlapping prior tips for one team")
        streak = 0
        continuing = True
        previous = None
        for game in recent:
            site = game.get("venue")
            require(isinstance(site, dict), "missing reviewed prior venue")
            h, a, n, loc = played_at(site, cutoff, game["event_id"], venues)
            require(team in (h, a), "prior site team mismatch")
            identity = (h, a, n, site["venue_id"], instant(game["start_utc"]))
            require(prior_sites.setdefault(game["event_id"], identity) == identity,
                    "inconsistent shared prior game venue")
            if previous is None:
                previous = loc
            continuing = continuing and a == team and not n
            streak += int(continuing)
        prefix = "ctx_travel_" + side + "_"
        now_offset = start.astimezone(current[2]).utcoffset()
        last_offset = start.astimezone(previous[2]).utcoffset()
        out[prefix + "since_prior_venue_miles"] = distance_miles(previous, current)
        out[prefix + "eastward_offset_hours"] = (now_offset - last_offset).total_seconds() / 3600
        out[prefix + "prior_away_streak_14d"] = streak
        if side == "home":
            out[prefix + "returning_home"] = int(not neutral and streak > 0)
    return out
