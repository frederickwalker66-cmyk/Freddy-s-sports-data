"""Research-only integer winning-margin constraints for same-game tickets.

Given independently supplied home/away identities and the exact SIGNED
point spread from the selected team's perspective, show when a moneyline
plus spread constrains (or precludes) joint wins. This is logical geometry:
NO probability estimation, wagering advice, odds, or model modification.
Missing identities fail closed rather than guessing from team names.
"""
from collections import defaultdict
from math import ceil, floor, isfinite


def analyze_margin_overlap(legs):
    """Return diagnostic rows and flags; never infer team_side from selection.

    Expected optional 'team_side': 'home' or 'away' for each moneyline and
    point_spread selection. Point-spread 'line' includes the sign for the
    selected team: an away +6.5 side wins if home_margin < 6.5.
    Winning game margin is home score minus away score, an integer.
    Pushes/ties are NOT counted as a winning parlay leg.
    """
    if not isinstance(legs, list):
        raise ValueError("legs_must_be_list")
    groups = defaultdict(list)
    for number, leg in enumerate(legs, 1):
        if not isinstance(leg, dict):
            raise ValueError("leg_must_be_object")
        if leg.get("market") not in ("moneyline", "point_spread"):
            continue
        side = leg.get("team_side")
        if side is not None and (not isinstance(side, str) or side not in ("home", "away")):
            raise ValueError("invalid_team_side")
        if not isinstance(leg.get("event_id"), str) or not leg["event_id"].strip():
            raise ValueError("event_id_required")
        groups[(leg.get("league"), leg["event_id"])].append((number, leg))
    outcomes, flags = [], set()
    for (league, event), records in sorted(groups.items(), key=lambda v: str(v[0])):
        moneylines = [(n, l) for n, l in records if l["market"] == "moneyline"]
        spreads = [(n, l) for n, l in records if l["market"] == "point_spread"]
        if not moneylines or not spreads:
            continue
        numbers = [n for n, _ in records]
        if any(leg.get("team_side") not in ("home", "away") for _, leg in records):
            outcomes.append({"league": league, "event_id": event, "leg_numbers": numbers,
                             "status": "UNRESOLVED_TEAM_SIDE", "home_margin_min": None,
                             "home_margin_max": None, "number_of_integer_winning_margins": None})
            flags.add("moneyline_spread_team_side_unverified_block_joint_assessment")
            continue
        minimum, maximum = None, None
        for _, leg in records:
            side = leg["team_side"]
            if leg["market"] == "moneyline":
                bound = 1 if side == "home" else -1
                if side == "home":
                    minimum = bound if minimum is None else max(minimum, bound)
                else:
                    maximum = bound if maximum is None else min(maximum, bound)
            else:
                line = leg.get("line")
                if type(line) not in (int, float) or not isfinite(line):
                    raise ValueError("signed_spread_line_required")
                if side == "home":
                    bound = floor(-line) + 1
                    minimum = bound if minimum is None else max(minimum, bound)
                else:
                    bound = ceil(line) - 1
                    maximum = bound if maximum is None else min(maximum, bound)
        empty = minimum is not None and maximum is not None and minimum > maximum
        count = (maximum - minimum + 1 if minimum is not None and
                 maximum is not None and not empty else 0 if empty else None)
        row = {"league": league, "event_id": event, "leg_numbers": numbers,
               "status": "NO_JOINT_WINNING_MARGIN" if empty else "CONSTRAINED_JOINT_WIN",
               "home_margin_min": minimum, "home_margin_max": maximum,
               "number_of_integer_winning_margins": count}
        outcomes.append(row)
        flags.add("moneyline_spread_requires_joint_margin_review")
        if empty:
            flags.add("moneyline_spread_joint_win_mathematically_impossible")
        elif count is not None and count <= 7:
            flags.add("moneyline_spread_only_seven_or_fewer_winning_margins")
    return {"margin_overlap_groups": outcomes, "margin_overlap_warning_codes": sorted(flags),
            "probability_estimated": False, "champion_001_modified": False}


# Explicit NBA integer counting-stat markets. No inference from selection text.
_PROP_COMPONENTS = {
    "pts": {"pts"}, "points": {"pts"}, "reb": {"reb"}, "rebounds": {"reb"},
    "ast": {"ast"}, "assists": {"ast"},
    "pra": {"pts", "reb", "ast"}, "points+rebounds+assists": {"pts", "reb", "ast"},
    "pr": {"pts", "reb"}, "points+rebounds": {"pts", "reb"},
    "pa": {"pts", "ast"}, "points+assists": {"pts", "ast"},
    "ra": {"reb", "ast"}, "rebounds+assists": {"reb", "ast"},
}


def analyze_player_prop_overlap(legs):
    """Show necessary joint-win constraints, not probabilities or forecasts.

    Requires explicit league, event, player, stat, direction and numeric line.
    Only supported nonnegative integer counting stats are compared.
    Unknown metadata is reported, never parsed from free-text selections.
    """
    groups = defaultdict(list)
    for n, leg in enumerate(legs, 1):
        if leg.get("league") != "nba" or leg.get("market") != "player_prop":
            continue
        event, player = leg.get("event_id"), leg.get("player_name")
        if isinstance(event, str) and event.strip() and isinstance(player, str) and player.strip():
            groups[(event, player.strip().casefold())].append((n, leg))
    rows, flags = [], set()
    for (event, player), records in sorted(groups.items()):
        if len(records) < 2:
            continue
        parsed = []
        for n, leg in records:
            stat = leg.get("prop_stat")
            direction = leg.get("direction")
            line = leg.get("line")
            components = _PROP_COMPONENTS.get(stat.strip().lower().replace(" ", "")) if isinstance(stat, str) else None
            if (not components or not isinstance(direction, str) or
                    direction.strip().lower() not in ("over", "under") or
                    type(line) not in (int, float) or not isfinite(line) or line < 0):
                flags.add("nba_joint_prop_metadata_missing_or_unsupported")
                continue
            direction = direction.strip().lower()
            bound = floor(line) + 1 if direction == "over" else ceil(line) - 1
            parsed.append((n, components, direction, bound))
        for n, over, direction, minimum in parsed:
            if direction != "over":
                continue
            for m, under, other_direction, maximum in parsed:
                if other_direction != "under":
                    continue
                if over <= under and minimum > maximum:
                    rows.append({"event_id": event, "player_name_as_supplied_casefold": player,
                                 "leg_numbers": [n, m], "status": "NO_JOINT_WIN",
                                 "over_minimum": minimum, "under_maximum": maximum})
                    flags.add("nba_joint_prop_win_mathematically_impossible")
                elif under < over:
                    remaining = max(0, minimum - maximum)
                    rows.append({"event_id": event, "player_name_as_supplied_casefold": player,
                                 "leg_numbers": [n, m], "status": "NECESSARY_REMAINING_STAT_MINIMUM",
                                 "remaining_components": sorted(over - under),
                                 "minimum_remaining_total": remaining,
                                 "over_minimum": minimum, "under_maximum": maximum})
                    flags.add("nba_joint_prop_component_constraint_requires_review")
    return {"groups": rows, "warning_codes": sorted(flags), "probability_estimated": False,
            "champion_001_modified": False}
