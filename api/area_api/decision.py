"""The MCP decision layer (round 3; docs/architecture/mcp-decision-layer.md §7): a must's tier from the quality of the
fact behind it, one sort key for the shortlist, and the words that go with them.

The map's match model (match_model) is not changed: this layer reads its components and adds keys to them.
- A place's minutes are `measured` (a journey planner's answer), `modelled` (our route model, a routed row),
  `estimate` (straight-line or rail estimate) or `unknown` (a nearest-of-a-kind walk too long to be real).
- A must is met only on a measured answer within the limit, or on modelled minutes whose upper end (minutes + the
  route type's margin) is within it and whose area has no National Rail beside the routed lines. Modelled transit
  minutes over the limit whose range's quick end is within it are unverified (within-range-low), never out. A miss on routed or
  measured minutes fails, and so does an estimate whose quick end is over the limit (round 4, 2e); anything else is
  unverified, with reasons. A must on a coverage gap leaves the area out, counted in gapLeftOut.
- The shortlist order is (tier, budget band, -standing, area id), or for a typed search (budget band is within
  first, tier, band, -standing, area id): what rankBasis says is the order.
"""
from __future__ import annotations

from typing import Any, Mapping


# Minutes a modelled journey may run over its median, by route type, until commute.COMMUTE_MARGIN (WS-B) is loaded:
# tube only 5, Overground or Elizabeth line 10. An unknown route type takes the widest transit margin (the estimate
# kinds' margins in COMMUTE_MARGIN are for estimates, never for routed minutes).
DEFAULT_COMMUTE_MARGIN = {"tube": 5, "overground": 10, "elizabeth": 10}
TRANSIT_ROUTE_TYPES = ("tube", "overground", "elizabeth", "bus")
# A nearest-of-a-kind walk longer than this is a gap in the place data, not a distance (round 2: a pool 2 h away).
CATEGORY_WALK_GAP_MINUTES = 45
# A straight-line estimate with no range of its own (a nearest-of-a-kind walk): the real trip may be this many minutes
# either side, so one more than this over its target fails and one inside it is unverified (round 4, 2e).
CROW_FLY_SLACK_MINUTES = 5
# Names gapLeftOut keeps per must (the count covers them all).
GAP_NAMES = 5
LOCAL_TARGETS = ("category", "school", "school-filter")
TIERS = {"met": 0, "unverified": 1, "failed": 2}
# mustStatus keeps the words assistants already read: unknown is the unverified tier.
MUST_STATUS = {"met": "met", "unverified": "unknown", "failed": "failed"}
BUDGET_BANDS = {"within": 0, "stretch": 1, "over": 2, "unknown": 3}
ORDERED_BY = ("tier (every must met, then unverified), then budget band (within, stretch, over, unknown), then "
              "standing (highest first), then area id")
# A typed search (a home type and a budget, round 4 2d): every within-budget area before any stretch one.
ORDERED_BY_TYPED = ("budget band within first, then tier (every must met, then unverified), then budget band "
                    "(stretch, over, unknown), then standing (highest first), then area id")
# Row keys match_model does not pass on: WS-B's flag and its one commute fact (`fact`: quality, range, routeType),
# kept on the component as rowFact.
ROW_FLAGS = ("nationalRailMixed", "routeType", "fact")


def commute_margin(route_type: str | None) -> int:
    from . import commute  # commute builds on personal_places; read lazily, as home_search does

    margins = getattr(commute, "COMMUTE_MARGIN", None) or DEFAULT_COMMUTE_MARGIN
    if route_type in margins:
        return margins[route_type]
    return max((margins[kind] for kind in TRANSIT_ROUTE_TYPES if kind in margins), default=max(margins.values()))


def is_place(component: Mapping[str, Any]) -> bool:
    return component["factorId"].startswith("place:")


def annotate(pack: Mapping[str, Any], place_items: list[Mapping[str, Any]], rows: list[Mapping[str, Any]]) -> None:
    """Adds to each place component what its tier needs: the place's mode, the row's route type and
    nationalRailMixed (match_model passes on fewer row flags), and coverageGap for a nearest-of-a-kind walk over
    CATEGORY_WALK_GAP_MINUTES. An area out only because such a gap missed a must stays out: pack gapLeftOut counts
    them per must, with the first GAP_NAMES names (round 4, 2e: our place data can miss a venue, so the caveat
    says to pin one)."""
    items = {f"place:{item['id']}": item for item in place_items}
    pack["gapLeftOut"] = {}
    if not items:
        return
    flags = {(row["geography_id"], row["factor_id"]): row for row in rows
             if row.get("factor_id") in items and any(row.get(key) for key in ROW_FLAGS)}
    left_out: dict[str, list[str]] = {}
    for result in pack["values"]:
        gaps = set()
        for component in result["components"]:
            item = items.get(component["factorId"])
            if item is None:
                continue
            component["mode"] = item["mode"]
            row = flags.get((result["geographyId"], component["factorId"]), {})
            component.update({"rowFact" if key == "fact" else key: row[key] for key in ROW_FLAGS if row.get(key)})
            if item["target"]["kind"] in LOCAL_TARGETS and item["mode"] == "walk" \
                    and (component.get("rawValue") or 0) > CATEGORY_WALK_GAP_MINUTES:
                component["coverageGap"] = True
                gaps.add(f"{component['factorId']}:outside")
        if gaps and result["excluded"] and set(result["unmetLimits"]) <= gaps:
            name = result.get("name") or result["geographyId"]
            for gap in gaps:
                left_out.setdefault(gap.removesuffix(":outside"), []).append(name)
    pack["gapLeftOut"] = {factor_id: {"count": len(names), "names": sorted(names)[:GAP_NAMES]}
                          for factor_id, names in sorted(left_out.items())}


def fact_quality(component: Mapping[str, Any]) -> str:
    """A place component's quality as a fact: the row's own fact when it has one, else a routed row (quality
    observed, R5) is modelled, not measured."""
    if component.get("coverageGap"):
        return "unknown"
    row_quality = (component.get("rowFact") or {}).get("quality")
    if row_quality in ("measured", "modelled", "estimate", "unknown"):
        return row_quality
    if component.get("quality") == "measured":
        return "measured"
    if component.get("quality") == "fallback":
        return "estimate"
    return "modelled"


def upper_minutes(component: Mapping[str, Any]) -> float:
    """The top of a place's minutes: a modelled trip's own range top (the row's fact), else a modelled transit trip
    plus its route type's margin."""
    minutes = component.get("rawValue") or 0
    if fact_quality(component) != "modelled":
        return minutes
    row_fact = component.get("rowFact") or {}
    if row_fact.get("range"):
        return max(minutes, row_fact["range"][1])
    if component.get("mode", "transit") == "transit":
        return minutes + commute_margin(component.get("routeType") or row_fact.get("routeType"))
    return minutes


def minutes_range(component: Mapping[str, Any]) -> tuple[float, float]:
    """The quick and slow ends of a place's minutes: the row's own range, else an estimate's minutes ±
    CROW_FLY_SLACK_MINUTES (a pinned walk's fact is one figure, [v, v]: no range of its own), else the minutes up to
    upper_minutes."""
    minutes = component.get("rawValue") or 0
    row_range = (component.get("rowFact") or {}).get("range")
    if row_range and row_range[0] != row_range[1]:
        return min(minutes, row_range[0]), max(minutes, row_range[1])
    if fact_quality(component) == "estimate":
        return max(0, minutes - CROW_FLY_SLACK_MINUTES), minutes + CROW_FLY_SLACK_MINUTES
    return minutes, upper_minutes(component)


def place_status(component: Mapping[str, Any]) -> tuple[str, list[str]]:
    """met, unverified or failed for a place's minutes against its limit, and why it is not met. An estimate or
    modelled trip whose quick end is over the limit fails (a straight-line walk: over the limit + CROW_FLY_SLACK).
    With find_areas' live check: a near miss waits for TfL (unverified), and a place TfL gave no answer for is never
    met on the model (live-unavailable)."""
    quality = fact_quality(component)
    if quality == "unknown":
        return "unverified", ["coverage-gap"]
    target = component.get("targetMinutes")
    if component.get("liveNearMiss") and quality != "measured":
        # Over the limit on the model but near it: find_areas keeps it only once TfL measures it within (live check).
        return "unverified", ["live-near-miss"]
    if quality in ("estimate", "modelled") and target is not None and minutes_range(component)[0] > target:
        return "failed", []
    if quality == "estimate":
        return "unverified", ["estimate"] + (["live-unavailable"] if component.get("liveUnavailable") else [])
    if component["fit"] <= 0 and quality == "modelled" and component.get("withinRangeLow"):
        # The median is over the limit, the range's quick end within it (match_model.routed_range_low).
        return "unverified", ["within-range-low"]
    if component["fit"] <= 0:
        return "failed", []
    if quality == "measured":
        measured = (component.get("rowFact") or {}).get("value", component.get("rawValue"))
        return ("met", []) if target is None or measured is None or measured <= target else ("failed", [])
    reasons = []
    if component.get("nationalRailMixed"):
        reasons.append("national-rail-mixed")
    if component.get("nationalRailNotModelled"):
        # A National Rail-only area on routed minutes: get_commute says the trains are not modelled (B1-nr-mixed).
        reasons.append("national-rail-not-modelled")
    if target is not None and upper_minutes(component) > target:
        reasons.append("modelled-inside-margin")
    if component.get("liveUnavailable"):
        # The live check was on but TfL gave no answer: modelled minutes never make a must met.
        reasons.append("live-unavailable")
    return ("unverified", reasons) if reasons else ("met", [])


def must_status(component: Mapping[str, Any]) -> tuple[str | None, list[str]]:
    """A must component's tier and reasons; None for a ranked criterion. A range or budget must on a parent area's
    value (quality fallback) is still judged on data."""
    if not component.get("must"):
        return None, []
    if is_place(component):
        return place_status(component)
    return ("met" if component["fit"] > 0 else "failed"), []


def area_tier(result: Mapping[str, Any], budget_unknown: bool = False) -> tuple[str | None, list[str]]:
    """The area's tier (failed, else unverified, else met; None without musts) and its reasons in order."""
    statuses, reasons = set(), []
    for component in result["components"]:
        status, why = must_status(component)
        if status is not None:
            statuses.add(status)
            reasons += [reason for reason in why if reason not in reasons]
    if budget_unknown:
        statuses.add("unverified")
        reasons.append("budget-unknown")
    tier = next((name for name in ("failed", "unverified", "met") if name in statuses), None)
    return tier, reasons


def without_gaps(values: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The results as standing should see them: a coverage gap is missing data, so it beats nobody and nobody beats
    it. One view per result, in order (the result itself when it has no gap)."""
    return [result if not any(c.get("coverageGap") for c in result["components"]) else
            {**result, "components": [c for c in result["components"] if not c.get("coverageGap")]}
            for result in values]


def budget_band(estimate: Mapping[str, Any], typed: bool) -> str:
    """within, stretch, over or unknown. A typed search is judged on the same-type figure only: the £/m² ballpark
    (priceBasis ballpark-ppm) or a figure marked implausible is unknown."""
    if typed and (estimate.get("priceBasis") == "ballpark-ppm" or estimate.get("plausibility") == "low"):
        return "unknown"
    return estimate["budgetFit"]


# A buy ballpark (£/m² × an assumed floor area) reads as a range this share either side (round 4, 2g).
BALLPARK_SPREAD = 0.15


def budget_label(estimate: Mapping[str, Any], band: str, max_budget: int, market: str,
                 home_type: str | None, typical: Mapping[str, Any] | None = None) -> str:
    """The budget in plain words. "within budget" only for a same-type figure at or under it. A same-type figure is
    every size of the type (never "2-bed"), with its middle half when known and its sales; a ballpark is a range."""
    price = estimate.get("estimatedPrice")
    if price is None or band == "unknown":
        return f"no same-type {home_type} price: budget fit unknown" if home_type else "budget fit unknown"
    if home_type:
        figure = typical or {}
        spread = f", middle half £{figure['p25']:,}-£{figure['p75']:,}" if figure.get("p25") and figure.get("p75") \
            else ""
        sample = f" ({figure['n']} sales, {figure['windowMonths']} months)" if figure.get("n") else ""
        amount = f"typical {home_type}, all sizes ~£{int(price):,}{spread}{sample}"
    elif market == "rent":
        amount = f"borough average rent ~£{int(price):,}/month"
    else:
        low, high = (int(round(price * (1 + side * BALLPARK_SPREAD), -4)) for side in (-1, 1))
        amount = f"ballpark about £{low:,}-£{high:,}, estimate"
    if band == "within":
        return f"within budget: {amount}" if home_type else f"{amount}, at or under the budget"
    return f"{amount}, {round(100 * (price - max_budget) / max_budget)}% over"


def sort_key(tier: str | None, band: str, standing: float | None, area_id: str, typed: bool = False) -> tuple:
    """The one shortlist order; a typed search puts every within-budget area first (round 4, 2d)."""
    key = (TIERS[tier or "met"], BUDGET_BANDS[band], -(standing if standing is not None else -1.0), area_id)
    return (band != "within", *key) if typed else key


def fit_class(tier: str | None, band: str) -> str | None:
    """An area's part in its group's counts (find_areas levels): fit = every must met and within budget; near = an
    unverified must or a stretch (an unknown price under a budget must is the unverified tier); None otherwise (a
    failed must, over budget, an unknown price with every must met)."""
    if tier == "failed" or band == "over":
        return None
    if band == "within":
        return "near" if tier == "unverified" else "fit"
    return "near" if band == "stretch" or tier == "unverified" else None


def ordered_by(typed: bool) -> str:
    return ORDERED_BY_TYPED if typed else ORDERED_BY
