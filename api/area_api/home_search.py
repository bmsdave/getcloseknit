"""Conversation-grade home-search tools.

The area tools in `tools.py` answer one evidence question each. These sit on
top of them for an agent helping a household choose where to live: plain
parameters instead of a preference-profile document, a short shortlist
instead of every scored area, a rough budget fit, and links back to the
website and to the property portals' own searches. Nothing here reads,
stores or ranks listings: the portal links open the portal's search in the
user's browser, and `assess_listing` only compares a listing the user brings
against local evidence.
"""
import datetime
import hashlib
import json
import logging
import math
import re
import threading
import time
from collections import OrderedDict
from typing import Annotated, Any, Literal, Mapping
from urllib.parse import quote

from psycopg.errors import QueryCanceled
from pydantic import ConfigDict, Field, field_validator

from . import (civic, custom_criteria, envelope, evidence, feature_flags, market_depth, match_model,
               regions, repository, search_text, share_links, usage)
from . import answer_cache, area_levels, commute, coverage, decision, facts, guidance, guided, kinds, listing_costs, live_tfl
from . import reach
from . import scope as scope_module
from .listing_costs import SDLT_IN_FORCE_ON
from .matching import DEFAULT_DIRECTION, MAX_ZONES, build_match_pack, limit_id, validate_match_request
from .toolspec import StrictInput, ToolContext, ToolSpec

logger = logging.getLogger(__name__)

AREA_ID_PATTERN = r"^uk:(lsoa|msoa|lad|borough):[A-Z]\d{8}$"  # an old uk:borough: id too (R2)
LSOA_ID_PATTERN = r"^uk:lsoa:E\d{8}$"
BOROUGH_ID_PATTERN = r"^uk:(lad|borough):E\d{8}$"  # an old uk:borough: id too (R2)
STATION_ID_PATTERN = r"^osm:[nwr]\d{1,15}$"
POSTCODE_PATTERN = r"^\s*[A-Za-z]{1,2}\d[A-Za-z\d]?\s*\d[A-Za-z]{2}\s*$"
PRICE_METRIC = "price-per-square-metre"
DEPRIVATION_METRIC = "deprivation"

# Factors the active release can score. Affordability is judged against the budget below;
# schools, commute and growth are not scored yet (the overview lists nearby schools instead).
# Household income and social renting are not priorities here (matching.RETIRED_FACTOR_IDS);
# they rank (rank_areas_by_metric) and are My match ranges on the web. Deprivation is the
# official IMD decile (1 = most deprived).
Priority = Literal["crime", "station-access", "market-level", "deprivation",
                   "noise", "disorder", "epc-share", "leasehold-share", "good-primaries"]
# The family default (agent feedback 25): the map's own count of good primaries as a priority. It fits fully from
# GOOD_PRIMARIES_FULL_FIT schools, falls to nothing at none; a must keeps areas with at least one.
GOOD_PRIMARIES = "good-primaries"
GOOD_PRIMARIES_LAYER = "good-schools-nearby"
GOOD_PRIMARIES_FULL_FIT = 2
# What each quick criterion (migration 028) measures, said once per answer that weighs it.
# The air-no2 key is a layer id (air has no wizard factor); the rest are factor names.
QUICK_CAVEATS = {
    "air-no2": "Clean air is the modelled yearly mean nitrogen dioxide (NO2) at the area's homes, 2022 "
               "(London Atmospheric Emissions Inventory 2022, Greater London Authority and Transport "
               "for London): modelled, not measured. The WHO guideline is 10 µg/m³, the UK legal limit 40.",
    "noise": "Noise is the share of homes at 55 dB Lden or more from road, rail or aircraft (Defra strategic "
             "noise maps, 2022): modelled, not measured, and blind to neighbours or nightlife.",
    "disorder": "Visible disorder counts anti-social behaviour, criminal damage and arson and public order "
                "incidents per 1,000 residents over 12 months (police.uk); busy centres with few residents come out high.",
    "epc-share": "Energy rating is the share of homes with an EPC rated A-C; only homes with a certificate count, "
                 "and a certificate can be up to 10 years old.",
    "leasehold-share": "Leasehold share is the share of last year's sales recorded as leasehold, not the share of "
                       "homes; with mostly leasehold, check the years left on the lease and the service charge.",
}

# Rough London floor areas by bedroom count, used only to turn a local £/m² median into a
# ballpark price. An assumption, stated in every answer that uses it.
TYPICAL_FLOOR_AREA = repository.TYPICAL_FLOOR_AREA
STRETCH = 1.15
IN_LINE = 0.10
CANDIDATE_POOL = 6
# With no zones at most ceil(top_n/4) areas per local authority, so the pool is read deeper.
LAD_CAP_POOL = 4
# assess_listing safety net (issue #213): a buy-mode asking price below this is almost
# certainly a monthly rent entered as a sale price.
MIN_PLAUSIBLE_BUY_PRICE = 20_000
# assess_listing plausibility: beyond this |differencePercent| the price basis itself is
# suspect (a part share, a weekly rent, an auction price, rent entered as a sale price);
# confidence drops to low and a caveat names the basis to check.
PLAUSIBILITY_DIFFERENCE_PCT = 60
# A week of rent, annualised, in calendar months.
WEEKS_PER_MONTH = 52 / 12
SHARED_OWNERSHIP = "shared-ownership"


class PriorityInput(StrictInput):
    factor: Priority = Field(description=(
        "[id] (id reads as factor.) crime = recorded crime rate; station-access = walk minutes to the nearest station; "
        "market-level = local £/m² price level; deprivation = official deprivation decile (IMD), 1 = most deprived; "
        "noise = share of homes at 55 dB+ from road, rail or aircraft; disorder = anti-social behaviour, "
        "criminal damage and public order per 1,000 residents; epc-share = share of homes rated EPC A-C "
        "(energy efficiency, running costs); leasehold-share = share of recent sales that were leasehold; "
        "good-primaries = state primaries within 1.5 km in England's top 25% for KS2, a family's default "
        "(no direction): 2+ fit fully, must = at least 1."))
    importance: int = Field(ge=1, le=5, description="[rank weight] 1 = nice to have … 5 = essential.")
    direction: Literal["higher", "lower"] | None = Field(default=None, description=(
        "[rank weight] Which end the household prefers. Default: lower crime, shorter walks, lower prices, "
        "a higher deprivation decile, less noise, less disorder, more homes rated A-C, "
        "fewer leasehold sales."))
    must: bool = Field(default=False, description=(
        "[option] True = a filter: only areas in the better half of their region for it (no weight). False = ranked by "
        "importance: the better half fits fully, the next quarter of the region partly, the rest not at all."))


class RangeInput(StrictInput):
    layer: str = Field(pattern=r"^(custom:)?[a-z0-9][a-z0-9-]{0,59}$", description=(
        "[id] Any map layer from list_metrics (e.g. noise, crime, station-access, nature-score, "
        "price-per-square-metre, food-hygiene), or disorder, epc-share, leasehold-share. Never a "
        "Census (census-*, student-share) layer. For schools use places=[{top_school: N}] or "
        "places=[{school: {...}}]."))
    scale: Literal["value", "percentile"] = Field(default="percentile", description=(
        "[option] percentile = bounds are percentiles of the value within each area's region (London's areas among "
        "London's), 0 = lowest, 100 = highest (e.g. max 30 = the lowest 30% for noise); value = the layer's own unit."))
    min: float | None = Field(default=None, description="[rank weight] Lowest accepted value (or percentile).")
    max: float | None = Field(default=None, description="[rank weight] Highest accepted value (or percentile).")
    soft_min: float | None = Field(default=None, description="[rank weight] Below min the fit falls to 0 at soft_min (≤ min).")
    soft_max: float | None = Field(default=None, description="[rank weight] Above max the fit falls to 0 at soft_max (≥ max).")
    importance: int = Field(default=3, ge=1, le=5, description="[rank weight] 1 nice to have … 5 essential: sets its place in the order.")
    must: bool = Field(default=False, description=(
        "[option] True = a filter (no soft edge, no weight): a deal-breaker needs must true, else the range only ranks."))


class StationZoneInput(StrictInput):
    station_id: str = Field(pattern=STATION_ID_PATTERN, description="[id] Station id from search_places (osm:n…).")
    max_walk_minutes: int = Field(default=15, ge=5, le=30, description="[scope] Walking time to the station (5-30).")


# rank_schools / list_school_measures ids of the same measures, accepted as spellings of the filter's ids.
SCHOOL_MEASURE_ALIASES = {"ks2-rwm-expected": "ks2RwmExpected", "ks4-attainment8": "attainment8",
                          "ks4-progress8": "progress8", "ks4-em-grade5": "grade5EngMaths",
                          "census-fsm6-percent": "fsm6Share"}


class SchoolMeasureInput(StrictInput):
    id: Literal["englandTopPercent", "progress8", "attainment8", "grade5EngMaths", "ks2RwmExpected", "fsm6Share"] = Field(
        description=("[id] englandTopPercent = England top % (lower is better: at most the threshold); progress8, "
                     "attainment8, grade5EngMaths (%), ks2RwmExpected (%) = at least the threshold; fsm6Share = "
                     "free school meals % (at most). Latest published year per school; cohorts under 30 and "
                     "suppressed cells have no value and never pass."))
    threshold: float = Field(description="[filter: range] The threshold in the measure's own unit, e.g. 75 for KS2 RWM 75%.")

    @field_validator("id", mode="before")
    @classmethod
    def _measure_alias(cls, value: Any) -> Any:
        return SCHOOL_MEASURE_ALIASES.get(value, value) if isinstance(value, str) else value


class SchoolFilterInput(StrictInput):
    phases: list[Literal["primary", "secondary", "all-through", "private"]] | None = Field(
        default=None, description="[filter: exact] Phases kept (absent = all).")
    ofsted: list[Literal["outstanding", "good", "report-card", "requires-improvement", "inadequate", "not-inspected"]] | None = Field(
        default=None, description="[filter: exact] Ofsted standing kept, state schools only (absent = any).")
    establishments: list[Literal["academy", "free", "community", "voluntary", "foundation"]] | None = Field(
        default=None, description="[filter: exact] Type of establishment (absent = any).")
    gender: Literal["mixed", "girls", "boys"] | None = Field(default=None, description="[filter: exact] Intake (absent = any).")
    faith: Literal["faith", "none"] | None = Field(default=None, description="[filter: exact] Faith school or not (absent = any).")
    measure: SchoolMeasureInput | None = Field(default=None, description="[filter: range] One results measure and its threshold.")
    a_level_only: bool = Field(default=False, description="[filter: exact] Only sixth forms with a combined A-level rank.")

    def compact(self) -> str:
        """The filter as the map's ?schools= text (school_filter.py)."""
        from . import school_filter

        ofsted_ids = {"outstanding": "out", "good": "good", "report-card": "rc", "requires-improvement": "ri",
                      "inadequate": "inad", "not-inspected": "none"}
        value = school_filter.default()
        if self.phases is not None:
            value["phases"] = list(self.phases)
        if self.ofsted is not None:
            value["ofsted"] = [ofsted_ids[grade] for grade in self.ofsted]
        value.update(establishments=list(self.establishments or []), gender=self.gender, faith=self.faith,
                     aLevelOnly=self.a_level_only,
                     measure={"id": self.measure.id, "threshold": self.measure.threshold} if self.measure else None)
        text = school_filter.text(value)
        try:
            school_filter.parse(text)
        except ValueError as error:
            raise evidence.MalformedQuery(f"school filter: {error}") from None
        return text


class SchoolPlaceInput(StrictInput):
    filter: SchoolFilterInput = Field(description="[filter: exact] Which schools count (the same filter as the map's Schools filter).")
    within: int | None = Field(default=None, ge=100, le=10_000, description=(
        "[filter: range] Metres: only a matching school this close counts (straight line); beyond it the area has none."))


class AnyOfPointInput(StrictInput):
    latitude: float = Field(ge=-90, le=90, description="[input value] The point's latitude (from search_places).")
    longitude: float = Field(ge=-180, le=180, description="[input value] The point's longitude.")
    label: str | None = Field(default=None, max_length=60, description="[input value] What the point is, e.g. 'Crystal Palace NSC'.")


def _hide_time_band(schema: dict) -> None:
    """tools/list stays as it was while the reach map is off, as a public call reads the flag; the field is still
    accepted, and the answer says it was ignored."""
    with feature_flags.public_call():
        listed = feature_flags.reach_map()
    if not listed:
        schema["properties"].pop("time_band", None)


class PlaceInput(StrictInput):
    model_config = ConfigDict(extra="forbid", json_schema_extra=_hide_time_band)

    label: str = Field(min_length=1, max_length=60, description=(
        "[input value] What the place is, e.g. 'Office', 'PureGym Angel', 'Any park' (name reads as label, lat/lng as "
        "latitude/longitude)."))
    latitude: float | None = Field(default=None, ge=-90, le=90, description=(
        "[input value] A pinned place: its latitude (from search_places). For an address, `center` is its area's "
        "centre unless `centerPrecision` is `uprn`; never pin an LSOA centroid as the home."))
    longitude: float | None = Field(default=None, ge=-180, le=180, description="[input value] A pinned place: its longitude.")
    center: list[float] | None = Field(default=None, min_length=2, max_length=2, description=(
        "[input value] Instead of latitude/longitude: [longitude, latitude], the `center` search_places returns."))
    any_of: list[AnyOfPointInput] | None = Field(default=None, min_length=2, max_length=3, description=(
        "[input value] Near either of 2-3 pinned points ('either pool', 'either office'): each area counts the quickest one."))
    category: Literal["park", "cafe", "supermarket", "convenience", "gp", "pharmacy", "pub", "restaurant",
                      "gym", "pool", "sports_club", "step_free_station"] | None = Field(
        default=None, description=(
            "[filter: exact] Instead of a point: the nearest place of this kind (pool = public pool; step_free_station = a "
            "station TfL lists with lift access, or any DLR station or tram stop)."))
    brand: str | None = Field(default=None, max_length=40, description=(
        "[search: prefix] With a category: brands starting with this, any case, e.g. 'M&S', 'Waitrose' (supermarket), "
        "'PureGym' (gym); 'A or B' for either."))
    sport: str | None = Field(default=None, max_length=30, description="[search: contains] With sports_club: the sport, e.g. 'tennis', 'football'.")
    top_school: int | None = Field(default=None, ge=1, le=200, description=(
        "[input value] Instead of a point or category: near one of the region's top N state schools (by published results), "
        "e.g. 10. Top lists hold grammars and single-sex schools; a family starts with good-primaries. "
        "Living nearby never guarantees a place: say so."))
    school_phase: Literal["primary", "secondary"] = Field(default="secondary", description="[filter: exact] With top_school.")
    school_rank_by: Literal["results", "progress8"] = Field(default="results", description=(
        "[option] With top_school: rank by published results (default) or by Progress 8 (secondary only: progress "
        "pupils make from their primary results, latest published year 2023/24)."))
    school_selective: bool | None = Field(default=None, description=(
        "[filter: exact] With top_school: false leaves grammars out, true keeps only them; N counts those."))
    school_gender: Literal["mixed", "girls", "boys"] | None = Field(default=None, description=(
        "[filter: exact] With top_school: only this intake."))
    school: SchoolPlaceInput | None = Field(default=None, description=(
        "[filter: exact] Instead of top_school: the nearest school matching a filter (phase, Ofsted, type, intake, faith, one "
        "results measure ≥ a threshold), optionally within N metres; max_minutes still sets the trip."))
    mode: Literal["walk", "cycle", "transit", "car"] | None = Field(default=None, description=(
        "[option] How they get there (default transit for a pin, walk for a kind). car = typical weekday-morning traffic, "
        "no parking or charges: say so."))
    max_minutes: int = Field(default=30, ge=1, le=120, description="[rank weight] The longest trip they accept.")
    time_band: reach.ReachBand | None = Field(default=None, description=(
        "[option] When they travel, for a pinned London place by transit: weekday-am (default), weekday-day, "
        "weekday-pm, late-evening or saturday."))
    importance: int = Field(default=3, ge=1, le=5, description=(
        "[rank weight] 1 nice to have … 5 essential. A daily trip (work, the school run) goes right after their top priority, "
        "never last: lower in the order its weight is small."))
    must: bool = Field(default=False, description="[option] True when an area beyond max_minutes is out of the question.")


class CustomSetInput(StrictInput):
    label: str = Field(min_length=1, max_length=60, description="[input value] What the places are, e.g. 'Kebab shops'.")
    any: list[dict[str, str | list[str] | None]] = Field(min_length=1, max_length=6, description=(
        "[filter: exact] OR of matchers; a matcher ANDs OpenStreetMap tag tests over amenity, shop, leisure, tourism, sport, "
        "cuisine, healthcare, craft, office and brand: a value, a list of values, '*' (has the tag) or null "
        "(has no such tag). E.g. [{\"cuisine\": \"kebab\"}], [{\"amenity\": \"cafe\", \"brand\": null}] for "
        "independent cafés, [{\"cuisine\": \"specialty_coffee\"}] for coffee-led shops (specialty coffee, not a café "
        "with coffee on the menu; never a big chain), [{\"brand\": \"Greggs\"}]. religion/denomination are refused: places, not people."))


class CustomCriterionInput(StrictInput):
    id: str = Field(pattern=r"^[a-z0-9-]{1,24}$", description="[input value] Short id, e.g. 'kebab-cafe'.")
    label: str = Field(min_length=1, max_length=60, description="[input value] Name the user will see: descriptive, no brand or value words, e.g. 'Kebab shops vs cafés'.")
    sets: dict[Literal["a", "b", "c"], CustomSetInput] = Field(description=(
        "[input value] Sets of places: a (required), b for balance/share, c optional for count/density."))
    formula: Literal["count", "density", "per_resident", "balance", "share", "variety", "nearest"] = Field(description=(
        "[option] Prefer nearest for 'is one close' (straight-line walk minutes from the area's centre to the nearest A, up "
        "to 5 km) and per_resident for 'how much is around' (places in any set per 1,000 residents; the City of "
        "London is left out). The rest count inside the area's boundary, not by walking distance: count / density (per km² of the area) of places in any set; share A/(A+B); "
        "variety = distinct cuisines/sports among A; balance (A-B)/(A+B+5), -1 (more B) to +1 (more A)."))
    radiusMetres: int = Field(default=800, ge=200, le=2000, description=(
        "[input value] Kept for saved criteria and share links (200-2000 m); no formula uses it: leave the default."))


class CustomChoiceInput(StrictInput):
    preset_id: str | None = Field(default=None, description="[id] A ready-made criterion from list_custom_presets, e.g. 'kebab-cafe'.")
    criterion: CustomCriterionInput | None = Field(default=None, description="[input value] Or the user's own criterion.")
    importance: int = Field(default=3, ge=1, le=5, description="[rank weight] 1 nice to have … 5 essential.")
    direction: Literal["higher", "lower"] | None = Field(default=None, description=(
        "[rank weight] higher = more of it (more A for balance/share, closer for nearest); lower = less. Default: the preset's."))


class EvaluateCustomInput(StrictInput):
    preset_id: str | None = Field(default=None, description="[id] A ready-made criterion from list_custom_presets.")
    criterion: CustomCriterionInput | None = Field(default=None, description="[input value] Or the user's own criterion.")
    direction: Literal["higher", "lower"] | None = Field(default=None, description="[sort] Which end the user wants (for the top list and the map link).")
    area_ids: list[Annotated[str, Field(pattern=LSOA_ID_PATTERN)]] = Field(
        default_factory=list, max_length=10, description="[id] Also report these areas (LSOA ids from search_places).")
    top_n: int = Field(default=5, ge=1, le=5, description="[paging] How many top and bottom areas to list.")


class NoPresetArguments(StrictInput):
    pass


class FindAreasInput(StrictInput):
    market: Literal["buy", "rent"] = Field(default="buy", description="[option] Buying or renting.")
    max_budget: int = Field(gt=0, description="[filter: range] Maximum price in £ (buy) or £ per month (rent).")
    answers: dict[str, list[str]] | None = Field(default=None, description=(
        "[input value] {question id: [answer ids]} from describe_data(kind: 'questions')."))
    target_budget: int | None = Field(default=None, gt=0, description=(
        "[rank weight] Comfortable price; defaults to max less 8% (the site's own rule: £650k max → £600k)."))
    bedrooms: int = Field(default=2, ge=0, le=8, description="[input value] Bedrooms needed (0 = studio).")
    priorities: list[PriorityInput] = Field(default_factory=list, max_length=8, description=(
        "[rank weight] What matters, with importance 1-5 (ranked by importance, then the order given, which sets the "
        "weights). Translate the user's words: 'safe' → crime, "
        "'near the tube' → station-access, 'good value' → market-level, 'quiet' → noise, "
        "'no rough streets / graffiti' → disorder, 'low energy bills' → epc-share, 'freehold' → leasehold-share. "
        "must = only areas in their region's better half for it."))
    ranges: list[RangeInput] = Field(default_factory=list, max_length=8, description=(
        "[rank weight] Any other map layer as a range with soft edges: "
        "{layer: 'broadband-gigabit', scale: 'value', min: 90}. Bounds are percentiles within each area's region by "
        "default (London's areas among London's; min 90 = the region's top 10%); scale 'value' uses the layer's own "
        "unit. Only layers list_metrics shows."))
    budget_importance: int | None = Field(default=None, ge=1, le=5, description=(
        "[rank weight] Where the budget sits in the order (5 = first). Default: weighed as 5 but after the user's own "
        "importance-5 criteria. Fit 1 up to target_budget, falling to 0 at max_budget."))
    budget_must: bool = Field(default=False, description="[option] True = areas whose ballpark is over max_budget are out.")
    near_stations: list[StationZoneInput] = Field(default_factory=list, max_length=MAX_ZONES, description=(
        "[scope] Live within walking distance of these stations (e.g. on the user's commute line)."))
    boroughs: list[str] = Field(default_factory=list, max_length=MAX_ZONES, description=(
        "[scope] Live in these local authorities: ids (uk:lad:…, from search_places; London's are its boroughs, E09…) or "
        "names ('Waltham Forest'). Stations + local authorities ≤ 3; past 3 the first are searched, the rest named "
        "in caveats."))
    regions: list[str] = Field(default_factory=list, max_length=9, description=(
        "[scope] Only these English regions: codes (E12000007) or names ('london', 'south east'), or 'england' for all. "
        "Absent with no stations or boroughs: all of England is searched (ask 'London only, or further out?')."))
    exclude_boroughs: list[str] = Field(default_factory=list, max_length=20, description=(
        "[filter: exact] Local authorities (uk:lad:…) the user ruled out: none of their areas is suggested."))
    only_in_zones: bool = Field(default=True, description=(
        "[option] With stations/boroughs given: True = only areas inside them (a must Where criterion); False = ranked "
        "first in the order, the fit falling with distance outside (zone_soft_metres)."))
    zone_soft_metres: int = Field(default=match_model.DEFAULT_SOFT_METRES, ge=100, le=5000, description=(
        "[rank weight] Outside the zones the fit falls to 0 over this distance (when only_in_zones is False)."))
    exclude_area_ids: list[str] = Field(default_factory=list, max_length=100, description=(
        "[filter: exact] Areas the user already rejected — LSOA, MSOA or local authority geography ids (local authorities "
        "and MSOAs expand to their LSOAs) — so they are not suggested again."))
    include_over_budget: bool = Field(default=False, description="[option] Keep areas whose typical home looks over budget.")
    places: list[PlaceInput] = Field(default_factory=list, max_length=8, description=(
        "[rank weight] Where the household goes — work, a gym, a particular school, friends (pinned: latitude/longitude "
        "from search_places) or the nearest of a kind (category). Each becomes a criterion; must = hard limit."))
    liked_area_ids: list[str] = Field(default_factory=list, max_length=50, description=(
        "[id] Areas the user liked: carried into the map link and highlighted there."))
    property_type: Literal["house", "flat", "any"] = Field(default="any", description=(
        "[option] House or flat: the ballpark uses that type's own £/m² (sales of similar homes) and typicalPrice that "
        "type's sales."))
    top_n: int = Field(default=8, ge=1, le=20, description="[paging] How many areas to return.")
    custom: list[CustomChoiceInput] = Field(default_factory=list, max_length=custom_criteria.MAX_CUSTOM, description=(
        "[rank weight] The user's own criteria from places on the map ('more cafés than kebab shops', 'near gyms'): a preset_id "
        "or a criterion, each scored by its percentile within the area's region (London for a London area). Describes "
        "places, never who lives there."))
    segment: Literal[area_levels.SEGMENTS] | None = Field(default=None, description=(
        "[option] Who is searching: adds up to 2 facts they did not ask for (family: houses among sales, good primaries; "
        "first-time-buyer: leasehold share, price trend; renter or relocator: street crime, council tax band; "
        "landlord: gross yield, EPC; downsizer: GP walk, flood). Default: rent → renter, a school place → family."))
    detail: Literal["compact", "full"] = Field(default="compact", description=(
        "[option] compact (default): up to 16 facts per item, 3 standouts; full: every fact (~24), 5 standouts, "
        "evidence, journeys. get has the rest."))


class SimilarAreasInput(StrictInput):
    area_id: str = Field(pattern=LSOA_ID_PATTERN, description="[id] A neighbourhood (LSOA) the user liked.")
    cheaper: bool = Field(default=False, description=(
        "[option] Only areas with a £/m² price level at least cheaper_by_percent lower, and crime no more than "
        "10 percentile points worse."))
    cheaper_by_percent: int = Field(default=15, ge=1, le=60, description="[filter: range] With cheaper: how much lower the £/m² level is.")
    max_budget: int | None = Field(default=None, gt=0, description=(
        "[filter: range] With bedrooms or property_type: only areas whose price (the type's figure, else the ballpark) is within it."))
    bedrooms: int | None = Field(default=None, ge=0, le=8, description="[input value] Adds a ballpark price for this size.")
    property_type: Literal["house", "flat", "detached", "semi-detached", "terraced"] | None = Field(
        default=None, description=(
            "[option] The home type: estimatedPrice and the max_budget filter read the type's typical price, all sizes (the "
            "figure find_areas and get_area_overview quote for it)."))
    top_n: int = Field(default=6, ge=1, le=10, description="[paging] How many areas to return.")


class AreaOverviewInput(StrictInput):
    area_id: str = Field(pattern=AREA_ID_PATTERN, description="[id] Geography id, e.g. uk:lsoa:E01000951.")
    bedrooms: int | None = Field(default=None, ge=0, le=8, description="[input value] Adds a ballpark price for this size.")
    market: Literal["buy", "rent"] = Field(default="buy", description="[option] rent = the rent block leads the answer.")
    property_type: Literal["house", "flat", "detached", "semi-detached", "terraced"] | None = Field(
        default=None, description=("[option] typicalPrice for this home type, the figure find_areas and assess_listing quote "
                                   "for it (priceBasis says which); all types when omitted."))
    detail: Literal["summary", "full"] = Field(default="summary", description=(
        "[option] summary = priceTrend as the last 24 quarterly points; full = every monthly point."))


class FloodRiskInput(StrictInput):
    area_id: str = Field(pattern=AREA_ID_PATTERN, description="[id] Geography id, e.g. uk:lsoa:E01000951.")
    uprn: str | None = Field(default=None, pattern=r"^[0-9]+$",
                             description="[id] A home's UPRN for its own bands; without it, only the area's land bands.")
    postcode: str | None = Field(default=None, pattern=POSTCODE_PATTERN, description=(
        "[id] A home's postcode: how many of its homes sit in each band (level postcode), ahead of the area's land."))


class RentLevelsInput(StrictInput):
    area_ids: list[str] = Field(min_length=1, max_length=50,
                                description="[id] LSOA, MSOA or borough ids, e.g. uk:lsoa:E01000951 or uk:lad:E09000012.")
    bedrooms: int = Field(ge=1, le=8, description="[filter: exact] Bedroom count; the site shows rents per bedroom count.")


class SearchPlacesInput(StrictInput):
    q: str | None = Field(default=None, min_length=2, max_length=120, description=(
        "[search: contains] Any case: a station, borough, neighbourhood, street or venue (a pool, gym, sports centre). "
        "A full postcode matches exactly."))
    query: str | None = Field(default=None, min_length=2, max_length=120, description="[search: contains] Alias of q.")
    limit: int = Field(default=5, ge=1, le=10, description="[paging] Results per kind.")

    def text(self) -> str:
        if (self.q is None) == (self.query is None):
            raise evidence.MalformedQuery("give q (or its alias query), once")
        return self.q if self.q is not None else self.query


PropertyKind = Literal["house", "flat", "bungalow", "any"]
PROPERTY_KIND_DESCRIPTION = "[option] Home type for the portal filters (house, flat, bungalow or any)."


class ListingLinksInput(StrictInput):
    area_ids: list[str] = Field(min_length=1, max_length=10, description="[id] LSOA ids from find_areas.")
    market: Literal["buy", "rent"] = Field(default="buy", description="[option] Buying or renting.")
    max_price: int = Field(gt=0, description="[input value] £ (buy) or £ per month (rent).")
    min_bedrooms: int = Field(default=0, ge=0, le=8, description="[input value] Minimum bedrooms.")
    property_type: PropertyKind = Field(default="any", description=PROPERTY_KIND_DESCRIPTION)
    outcodes_per_area: int = Field(default=1, ge=1, le=3, description="[paging] Postcode districts per area (busiest first).")


class AssessListingInput(StrictInput):
    postcode: str = Field(pattern=POSTCODE_PATTERN, description="[input value] Full postcode of the listing, e.g. W5 2NU.")
    asking_price: int = Field(gt=0, description="[input value] £ (buy) or the rent in its rent_period (rent).")
    market: Literal["buy", "rent"] = Field(default="buy", description="[option] For sale or to rent.")
    rent_period: Literal["month", "week"] = Field(default="month", description=(
        "[option] The rent's period: month = £ per calendar month, week = £ per week "
        "(converted ×52/12 for the comparison)."))
    bedrooms: int | None = Field(default=None, ge=0, le=8, description="[input value] Bedrooms in the listing.")
    floor_area_sqm: float | None = Field(default=None, gt=5, lt=2000, description="[input value] Floor area in m² if the listing states it.")
    floor_area_sqft: float | None = Field(default=None, gt=50, lt=22000,
                                          description="[input value] Floor area in sq ft if the listing states it; "
                                                      "converted server-side (1 sq ft = 0.092903 m²).")
    property_type: Literal["detached", "semi-detached", "terraced", "flat"] | None = Field(
        default=None, description="[input value] Property type if the listing states it; used for a same-type comparison.")
    tenure: Literal["freehold", "leasehold", "share-of-freehold", "shared-ownership", "unknown"] = Field(
        default="unknown", description="[input value] Tenure if the listing states it; lease questions are hedged "
                                       "('If leasehold') when unknown and skipped for freehold.")
    share_percent: float | None = Field(default=None, ge=1, le=100, description=(
        "[input value] Shared-ownership share for sale, e.g. 25: the asking price is compared as "
        "asking_price ÷ share against whole-home prices. Omit when the listing does not state it "
        "(the verdict stays unknown)."))
    listing_url: str | None = Field(default=None, max_length=500, description="[input value] Echoed back for citation only.")


class WatchSpecInput(StrictInput):
    name: str = Field(min_length=2, max_length=60, description="[input value] Short name, e.g. 'Ealing 2-bed'.")
    area_ids: list[str] = Field(min_length=1, max_length=10, description="[id] LSOA ids to watch.")
    market: Literal["buy", "rent"] = Field(default="buy", description="[option] Homes for sale (buy) or to let (rent).")
    max_price: int = Field(gt=0, description="[input value] £ (buy) or £ per month (rent).")
    min_bedrooms: int = Field(default=0, ge=0, le=8, description="[input value] Fewest bedrooms (0 = studio or any).")
    property_type: PropertyKind = Field(default="any", description=PROPERTY_KIND_DESCRIPTION)
    must_haves: str = Field(default="", max_length=500, description=(
        "[input value] Free-text requirements the agent checks per listing (a list is joined with '; ')."))
    frequency: Literal["daily", "weekly"] = Field(default="daily", description="[option] How often the scheduled check runs.")


def build_profile(args: FindAreasInput, station_names: Mapping[str, str | None] | None = None) -> dict:
    """The preference-profile.v2 document the website and `match_areas` understand: one ordered
    list of criteria, by importance and then as given; a must is a filter. A station zone carries its
    name when known, so the shared search says "East Didsbury", never its osm id."""
    if len({item.factor for item in args.priorities}) != len(args.priorities):
        raise evidence.MalformedQuery("each priority factor may appear once")
    if not args.priorities and not args.ranges and not args.places and not args.custom:
        raise evidence.MalformedQuery("give at least one priority, range, place or custom criterion, e.g. "
                                      'priorities=[{"factor": "crime", "importance": 4}]')
    names = station_names or {}
    zones = [{"kind": "station", "stationId": item.station_id, "maxWalkMinutes": item.max_walk_minutes,
              **({"label": names[item.station_id][:80]} if names.get(item.station_id) else {})}
             for item in args.near_stations]
    zones += [{"kind": "borough", "id": borough} for borough in args.boroughs]
    if len(zones) > MAX_ZONES:
        raise evidence.MalformedQuery(f"at most {MAX_ZONES} stations and boroughs together")
    # The budget weighs as importance 5 by default, but sorts after the user's own criteria of equal importance:
    # "crime 5" leads the order, the budget follows (tier 1 sorts after tier 0 at the same importance).
    ranked: list[tuple[int, dict]] = [(args.budget_importance or 5, {"kind": "budget", "must": args.budget_must})]
    tiers = [1 if args.budget_importance is None else 0]
    for item in args.priorities:
        if item.factor == GOOD_PRIMARIES:
            ranked.append((item.importance, _good_primaries_criterion(item.must)))
            continue
        factor = {"factorId": item.factor, "direction": item.direction or DEFAULT_DIRECTION[item.factor],
                  "minimumUtility": match_model.DEFAULT_EDGE if item.must else None, "maximumUtility": None}
        criterion = match_model._factor_range(factor, item.must)
        ranked.append((item.importance, {key: value for key, value in criterion.items() if not key.startswith("_")}))
    seen_layers = {criterion["layer"] for _, criterion in ranked if criterion["kind"] == "range"}
    for item in args.ranges:
        if item.layer in seen_layers:
            raise evidence.MalformedQuery(f"{item.layer} is given twice")
        seen_layers.add(item.layer)
        ranked.append((item.importance, {"kind": "range", "layer": item.layer, "scale": item.scale, "min": item.min,
                                         "max": item.max, "softMin": None if item.must else item.soft_min,
                                         "softMax": None if item.must else item.soft_max, "must": item.must}))
    places: list[dict] = []
    for item in args.places:
        place = _place(item, {place["id"] for place in places})
        places.append(place)
        ranked.append((item.importance, {"kind": "place", **{key: place[key] for key in (
            "id", "label", "target", "mode", "targetMinutes", "timeBand") if key in place}, "must": item.must}))
    for item in args.custom:
        entry = _custom_entry(item)
        ranked.append((item.importance, {"kind": "custom", "criterion": entry["criterion"],
                                         "direction": entry["direction"], "must": False}))
    tiers += [0] * (len(ranked) - len(tiers))
    order = sorted(range(len(ranked)), key=lambda index: (-ranked[index][0], tiers[index], index))
    criteria = [ranked[index][1] for index in order]
    if zones:
        criteria.insert(0, {"kind": "where", "zones": zones, "softMetres": args.zone_soft_metres,
                            "must": args.only_in_zones})
    profile = {
        "schemaVersion": match_model.SCHEMA_V2, "market": args.market,
        "targetBudget": args.target_budget or default_target_budget(args.max_budget, args.market),
        "maximumBudget": args.max_budget, "bedrooms": args.bedrooms, "criteria": criteria,
    }
    if args.property_type != "any":
        profile["propertyType"] = args.property_type
    if args.liked_area_ids or args.exclude_area_ids:
        profile["marks"] = {"liked": list(args.liked_area_ids), "excluded": list(args.exclude_area_ids), "notes": {}}
    return profile


def _good_primaries_criterion(must: bool) -> dict:
    return {"kind": "range", "layer": GOOD_PRIMARIES_LAYER, "scale": "value",
            "min": 1 if must else GOOD_PRIMARIES_FULL_FIT, "max": None, "softMin": None if must else 0, "softMax": None,
            "must": must}


def _place(item: PlaceInput, taken: set[str]) -> dict:
    latitude, longitude = item.latitude, item.longitude
    if item.center is not None and latitude is None and longitude is None:
        longitude, latitude = item.center  # search_places' [longitude, latitude]
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise evidence.MalformedQuery(f"place '{item.label}': center is [longitude, latitude]")
    if item.category is None and item.top_school is None and item.school is None and item.any_of is None \
            and (latitude is None or longitude is None):
        raise evidence.MalformedQuery(
            f"place '{item.label}' needs a target: latitude and longitude from search_places (or its center), any_of, "
            'a category, top_school or school, e.g. {"label": "Office", "latitude": 51.5155, "longitude": -0.0922, '
            '"max_minutes": 40} or {"label": "Park", "category": "park", "mode": "walk", "max_minutes": 10}')
    if item.school is not None and item.top_school is not None:
        raise evidence.MalformedQuery(f"place '{item.label}': give top_school or school, not both")
    if item.top_school is None and (item.school_selective is not None or item.school_gender is not None):
        raise evidence.MalformedQuery(f"place '{item.label}': school_selective and school_gender go with top_school; "
                                      "for a school filter use school: {filter: {gender: …}}")
    base = re.sub(r"[^a-z0-9]+", "-", item.label.lower()).strip("-")[:18].strip("-") or "place"
    place_id, n = base, 2
    while place_id in taken:
        place_id, n = f"{base}-{n}", n + 1
    if item.school is not None:
        target = {"kind": "school-filter", "filter": item.school.filter.compact(),
                  **({"within": item.school.within} if item.school.within is not None else {})}
    elif item.top_school is not None:
        if item.school_rank_by == "progress8" and item.school_phase != "secondary":
            raise evidence.MalformedQuery("Progress 8 ranks secondary schools only")
        target = {"kind": "school", "phase": item.school_phase, "top": item.top_school,
                  **({"rankBy": "progress8"} if item.school_rank_by == "progress8" else {}),
                  **({"selective": item.school_selective} if item.school_selective is not None else {}),
                  **({"gender": item.school_gender} if item.school_gender else {})}
    elif item.any_of is not None:
        target = {"kind": "any-of", "points": [[point.latitude, point.longitude] for point in item.any_of]}
    elif item.category:
        target = {"kind": "category", "category": item.category,
                  **({"brand": item.brand} if item.brand else {}), **({"sport": item.sport} if item.sport else {})}
    else:
        target = {"kind": "point", "latitude": latitude, "longitude": longitude}
    local = target["kind"] not in ("point", "any-of")
    mode = item.mode or ("walk" if local else "transit")
    if local and mode == "transit":
        mode = "walk"
    return {"id": place_id, "label": item.label, "target": target, "mode": mode,
            "targetMinutes": item.max_minutes, "weight": item.importance, "must": item.must,
            **({"timeBand": item.time_band} if item.time_band else {})}


def _custom_criterion(preset_id: str | None, criterion: "CustomCriterionInput | None") -> tuple[dict, str]:
    """(definition, suggested direction) from a preset id or the user's own criterion."""
    if (preset_id is None) == (criterion is None):
        raise evidence.MalformedQuery("give exactly one of preset_id and criterion")
    if criterion is not None:
        definition = criterion.model_dump()
        return custom_criteria.normalise(definition), "higher"
    for preset in custom_criteria.presets()["presets"]:
        if preset["criterion"]["id"] == preset_id:
            return custom_criteria.normalise(preset["criterion"]), preset["direction"]
    raise evidence.MalformedQuery(f"unknown preset '{preset_id}': see list_custom_presets")


def _custom_entry(item: CustomChoiceInput) -> dict:
    definition, direction = _custom_criterion(item.preset_id, item.criterion)
    definition.pop("schemaVersion", None)
    return {"criterion": definition, "weight": item.importance, "direction": item.direction or direction}


# The site's Budget row (web lib/match-search.ts BUDGET_STRETCH): the comfortable end is the maximum less 8%,
# rounded to £5,000 (buy) or £50 a month (rent), so an agent's link and a typed budget read the same figures.
BUDGET_STRETCH = 0.08


def default_target_budget(max_budget: int, market: str) -> int:
    unit = 50 if market == "rent" else 5000
    # Half up, as JavaScript's Math.round (Python's round() would send a .5 to the even step).
    return min(max_budget, max(unit, math.floor(max_budget * (1 - BUDGET_STRETCH) / unit + 0.5) * unit))


def price_estimate(price_per_sqm: float | None, bedrooms: int | None, market: str,
                   max_budget: int | None = None, monthly_rent: Mapping[str, Any] | None = None) -> dict:
    """Ballpark price of a typical home of this size: local £/m² × an assumed floor area.
    For a rental, the borough's average monthly rent for the bedroom count (a rent row from
    repository.rent_rows), or unknown when there is none."""
    if market == "rent":
        return rent_estimate(price_per_sqm, monthly_rent, max_budget)
    if price_per_sqm is None or bedrooms is None:
        return {"pricePerSquareMetre": price_per_sqm, "estimatedPrice": None, "budgetFit": "unknown"}
    floor = TYPICAL_FLOOR_AREA.get(bedrooms, 160)
    estimate = round(price_per_sqm * floor, -3)
    return {"pricePerSquareMetre": round(price_per_sqm), "estimatedPrice": estimate,
            "assumedFloorArea": floor, "budgetFit": _budget_fit(estimate, max_budget)}


def _budget_fit(estimate: float, max_budget: int | None) -> str:
    if not max_budget:
        return "unknown"
    return "within" if estimate <= max_budget else "stretch" if estimate <= max_budget * STRETCH else "over"


def rent_estimate(price_per_sqm: float | None, rent: Mapping[str, Any] | None, max_budget: int | None) -> dict:
    if rent is None:
        return {"pricePerSquareMetre": price_per_sqm, "estimatedPrice": None, "budgetFit": "unknown"}
    monthly = int(rent["raw_value"])
    return {"pricePerSquareMetre": None if price_per_sqm is None else round(price_per_sqm),
            "estimatedPrice": monthly, "estimatedRent": {
                "monthly": monthly, "basis": "borough-average", "bedrooms": rent["bedrooms"],
                "boroughId": rent["carrier_geography_id"], "period": str(rent["period"])[:7],
                "sourceVersion": rent["source_release_id"]},
            "budgetFit": _budget_fit(monthly, max_budget)}


# Rent-mode notes for every answer that quotes a rent (research 2026-10 §3: referencing and the
# Renters' Rights Act, in force in England from 1 May 2026).
RENT_REFERENCING_MULTIPLE = 30
RENT_GUARANTOR_MULTIPLE = 36
RENT_REFERENCING_AS_OF = "Oct 2026"
RENT_CAVEATS = [
    "estimatedPrice for a rental is the borough's average monthly private rent for the bedroom count "
    "(ONS Price Index of Private Rents, new and existing tenancies): the same for every neighbourhood in "
    "a borough, a ballpark for screening and never the rent of a particular home. Studios and the City of "
    "London have no published figure, so their budget fit stays unknown.",
    f"Referencing: letting agents commonly look for a yearly income of about {RENT_REFERENCING_MULTIPLE}× the "
    f"monthly rent (a guarantor about {RENT_GUARANTOR_MULTIPLE}×): a typical agent rule, not law (Close Knit "
    f"research, {RENT_REFERENCING_AS_OF}); practice varies and is not measured.",
    "Renters' Rights Act (from 1 May 2026): a landlord may ask for at most one month's rent in advance and "
    "may not invite or accept offers above the advertised rent; deposits stay capped at five weeks' rent "
    "(six when the rent is £50,000 a year or more).",
]
# First caveat of assess_listing in rent mode: the sales comparison never ran here, so it must
# not be claimed (issue #160).
RENT_FIRST_CAVEAT = ("Compares the asking rent with the borough's average private rent for this many "
                     "bedrooms (ONS Price Index of Private Rents, new and existing tenancies); new lets "
                     "usually ask more. Not the rent of this home.")


def _find_areas(context: ToolContext, args: FindAreasInput) -> dict:
    stages = _Stages()
    try:
        out = _find_areas_staged(context, args, stages)
    except QueryCanceled as error:
        # The tool's error answer names the stage and how to make the next call lighter; the log has the stage too.
        logger.warning("find-areas code=query-timeout stage=%s ms=%d", stages.name, stages.total_ms())
        raise QueryCanceled(_timeout_message(stages.name)) from error
    stages.log_if_slow()
    return out


# A find_areas call slower than this logs its stages (find-areas code=slow), so a slow call on production says where.
SLOW_LOG_SECONDS = 5.0


class _Stages:
    """Wall time per stage of one find_areas call, in milliseconds: logged when the call is slow, named when the
    database times out."""

    def __init__(self) -> None:
        self.started = self.at = time.monotonic()
        self.name = "references"
        self.ms: dict[str, int] = {}

    def __call__(self, name: str) -> None:
        now = time.monotonic()
        self.ms[self.name] = self.ms.get(self.name, 0) + round((now - self.at) * 1000)
        self.name, self.at = name, now

    def total_ms(self) -> int:
        return round((time.monotonic() - self.started) * 1000)

    def log_if_slow(self) -> None:
        self("done")
        total = self.total_ms()
        if total >= SLOW_LOG_SECONDS * 1000:
            logger.info("find-areas code=slow ms=%d %s", total,
                        " ".join(f"{name}={ms}" for name, ms in self.ms.items()))


def _timeout_message(stage: str) -> str:
    return (f"find_areas ran out of database time in its {stage} stage. The first call after a release or a restart "
            "fills caches, so retry once; if it times out again, make the call lighter: pass regions (e.g. "
            "['london']) or boroughs rather than all of England, and drop or loosen a place criterion (a nearest "
            "place of a kind or a top_school place reads every area).")


def _no_stages(name: str) -> None:
    """The stage marker of a _shortlist call that keeps no times (find_similar_areas, open_shared_search)."""


def _find_areas_staged(context: ToolContext, args: FindAreasInput, stages: _Stages) -> dict:
    thin = guided.offer(args)
    args = guided.apply(args)
    if any(not re.fullmatch(BOROUGH_ID_PATTERN, borough) for borough in args.boroughs):
        args = args.model_copy(update={"boroughs": [_borough_id(context, borough) for borough in args.boroughs]})
    station_names = _validate_find_references(context, args)
    for borough in args.exclude_boroughs:
        if not re.fullmatch(BOROUGH_ID_PATTERN, borough):
            raise evidence.MalformedQuery(f"exclude_boroughs takes local authority ids (uk:lad:…), not '{borough}'")
    excluded_lsoas = _expand_excluded(context, list(args.exclude_area_ids) + list(args.exclude_boroughs))
    codes = resolve_regions(args.regions)
    served = scope_module.current(codes) if codes else None
    profile = build_profile(args, station_names)
    caveats = _find_caveats(args.market, args.property_type, _scores_schools(profile)) + thin
    if not codes and not args.near_stations and not args.boroughs and scope_module.current().level == "nation":
        caveats.append("Searched all of England; pass regions to narrow (e.g. regions=['london']).")
    return _shortlist(context, profile, top_n=args.top_n, include_over_budget=args.include_over_budget,
                      only_in_zones=args.only_in_zones, schema_version="tool-find-areas.v1",
                      caveats=caveats, excluded_lsoas=excluded_lsoas, served=served, strict_ranges=True,
                      answer_levels={"detail": args.detail, "segment": args.segment}, stages=stages)


def _borough_key(name: str) -> str:
    words = re.sub(r"[^a-z0-9 ]", " ", name.lower().replace("&", " and ")).split()
    text = " ".join(words)
    for prefix in ("london borough of ", "royal borough of "):
        text = text.removeprefix(prefix)
    if text != "city of london":  # "London" is not the City of London
        text = text.removeprefix("city of ")
    for suffix in (" city of", " county of", " borough", " council"):  # ONS: "Bristol, City of"
        text = text.removesuffix(suffix)
    return text


def _borough_id(context: ToolContext, text: str) -> str:
    """A local authority id for find_areas(boroughs): an id as given, else the local authority search_places finds
    under that name (round 4, 2h: "Waltham Forest")."""
    if re.fullmatch(BOROUGH_ID_PATTERN, text):
        return text
    found = context.reader.search_areas(text, limit=10, cancel=context.cancel)["results"]
    key = _borough_key(text)
    for row in found:
        if not row.get("addressId") and kinds.kind_of(row["geographyId"]) == kinds.LAD \
                and _borough_key(row.get("label") or "") == key:
            return row["geographyId"]
    raise evidence.MalformedQuery(f"unknown borough '{text}': pass a local authority id (uk:lad:…) or its name; "
                                  "see search_places")


# Region names find_areas(regions=…) understands besides the E12 codes; 'england' = no narrowing.
REGION_ALIASES = {"east": "E12000006", "east of england": "E12000006", "yorkshire": "E12000003",
                  "yorkshire and the humber": "E12000003", "greater london": "E12000007"}


def resolve_regions(names: list[str]) -> list[str]:
    """E12 codes for region codes or names (case and spacing forgiven); [] for none or 'england'."""
    by_name = {name.lower(): code for code, name in coverage.REGIONS.items()} | REGION_ALIASES
    codes: list[str] = []
    for text in names:
        key = " ".join(text.lower().replace("-", " ").replace("_", " ").split())
        if key in ("england", "all", "all of england"):
            return []
        code = text.strip().upper().removeprefix("UK:REGION:")
        code = code if code in coverage.REGIONS else by_name.get(key)
        if code is None:
            raise evidence.MalformedQuery(
                f"unknown region '{text}': use an E12 code or one of {', '.join(sorted(by_name))}, or 'england'")
        codes.append(code)
    return sorted(set(codes))


def _expand_excluded(context: ToolContext, exclude_ids: list[str]) -> frozenset:
    """Borough and MSOA ids expand to their LSOAs (as Where zones do); unknown ids fail
    fast with a typed invalid-query error. The profile keeps echoing the ids as given (#218)."""
    if not exclude_ids:
        return frozenset()
    with repository.evidence_connection() as connection:
        expanded, unknown = repository.expand_area_ids(connection, exclude_ids)
    if unknown:
        raise evidence.MalformedQuery(
            f"unknown excluded area '{sorted(unknown)[0]}': pass LSOA, MSOA or borough ids")
    return frozenset(expanded)


def _validate_find_references(context: ToolContext, args: FindAreasInput) -> Mapping[str, str | None]:
    """Unknown range layers, station ids and borough ids fail fast with a typed
    invalid-query error naming the id, the way unknown custom presets do (#217). The stations' names."""
    layers = [item.layer for item in args.ranges]
    if layers:
        published = {metric["id"] for metric in
                     context.reader.list_metrics(cancel=context.cancel)["metrics"]}
        presets = {entry["criterion"]["id"] for entry in custom_criteria.presets()["presets"]}
        for layer in layers:
            if layer.startswith("custom:"):
                preset_id = layer.split(":", 1)[1]
                if preset_id not in presets:
                    raise evidence.MalformedQuery(
                        f"unknown preset '{preset_id}': see list_custom_presets")
            elif layer not in match_model.LAYER_FACTORS and layer not in published \
                    and layer != repository.STREET_TREES_LAYER:
                raise evidence.MalformedQuery(f"unknown range layer '{layer}': see list_metrics")
    station_ids = [item.station_id for item in args.near_stations]
    borough_ids = list(args.boroughs)
    if station_ids or borough_ids:
        with repository.evidence_connection() as connection:
            known_stations, known_boroughs = repository.known_zone_references(
                connection, station_ids, borough_ids)
        for station_id in station_ids:
            if station_id not in known_stations:
                raise evidence.MalformedQuery(
                    f"unknown station '{station_id}': a station id (osm:n…) comes from search_places")
        for borough_id in borough_ids:
            if borough_id not in known_boroughs:
                raise evidence.MalformedQuery(f"unknown borough '{borough_id}': see search_places")
        return known_stations
    return {}


def _match_rows(context: ToolContext, profile: Mapping[str, Any], served: Any = None) -> list[dict]:
    """The match evidence for the profile, cut to the request's regions when it names some."""
    return context.load_match_rows(profile, served) if served is not None else context.load_match_rows(profile)


def _check_school_ranges(profile: Mapping[str, Any], rows: list[Mapping[str, Any]]) -> None:
    """A range on the schools layer reads the My match schools factor; without its rows in the active release it
    would rank nothing, so say how to ask for schools instead (A3)."""
    if any(item["layer"] == "schools" for item in _criteria(profile, "range")) \
            and not any(row["factor_id"] == "range:schools" for row in rows):
        raise evidence.MalformedQuery(
            "the schools range layer has no data in this release: for schools use places=[{top_school: N}] "
            "(near one of the region's top N state schools) or places=[{school: {filter: …}}]")


def _shortlist(context: ToolContext, profile: dict, *, top_n: int, include_over_budget: bool, only_in_zones: bool,
               schema_version: str, caveats: list[str], excluded_lsoas: frozenset = frozenset(),
               served: Any = None, strict_ranges: bool = False,
               answer_levels: Mapping[str, Any] | None = None, stages=_no_stages) -> dict:
    """Rank areas for a profile and keep a short, varied shortlist with ballpark prices and links. strict_ranges
    (find_areas): a range the release cannot score is an invalid query, not a silent half fit. answer_levels
    (find_areas: detail, segment): the answer big to small and facts (area_levels)."""
    validate_match_request(profile)
    stages("match-rows")
    rows = _match_rows(context, profile, served)
    stages("pack")
    if strict_ranges:
        _check_school_ranges(profile, rows)
    if not rows:
        raise evidence.ReleaseUnavailable("No validated factor release is loaded")
    pack = build_match_pack(profile, rows, **repository.match_zones(
        profile, context.load_zone_lsoas, context.load_zone_distances))
    place_items = _criteria(profile, "place")
    decision.annotate(pack, place_items, rows)
    gap_left_out = pack["gapLeftOut"]
    live_items = _live_items(place_items)
    if live_items:
        pack = _with_live_near_misses(pack, profile, live_items)
    standing = _standing_scores(pack)
    stages("prices")
    price = _price_levels(context, profile, rows, served)
    property_type = profile.get("propertyType")
    market, bedrooms, max_budget = profile["market"], profile.get("bedrooms", 2), profile["maximumBudget"]
    figures = None
    type_levels: dict = {}
    house_share: dict = {}
    if property_type and market == "buy":
        # One figure for the type (M3): the 36-month MSOA rows here, the 12-month rows per area on demand.
        kinds_read = {property_type, "flat"} | ({"house"} if property_type in repository.HOUSE_TYPES else set())
        levels = _with_connection(context, lambda connection: {
            kind: repository.type_price_rows(connection, kind, served) for kind in kinds_read}) or {}
        type_levels = {area_id: float(row["ppm"]) for area_id, row in levels.get(property_type, {}).items()}
        order = [result["geographyId"] for result in sorted(
            pack["values"], key=lambda item: (item["excluded"], *_base_key(item, standing)))]
        figures = _TypeFigures(context, property_type, levels, order)
        if property_type in repository.HOUSE_TYPES:
            house_share = _house_shares(levels)
    typed = figures is not None
    price = {**price, **type_levels}
    rents = context.reader.rent_levels(bedrooms) if market == "rent" else {}
    in_zones_only = only_in_zones and bool(match_model.profile_zones(profile))

    def estimate_for(area_id: str, fetch: bool = True) -> dict:
        estimate = price_estimate(price.get(area_id), bedrooms, market, max_budget, monthly_rent=rents.get(area_id))
        if figures is None:
            return estimate
        return _typed_estimate(estimate, figures.get(area_id, fetch), property_type, max_budget)

    def estimate_known(area_id: str) -> dict:
        """The estimate without reading more sales (the emptiedBy walk covers every area)."""
        return estimate_for(area_id, fetch=False)

    zones = match_model.profile_zones(profile)
    pool = top_n * CANDIDATE_POOL * (1 if zones else LAD_CAP_POOL)
    cheapest_typed: list = [None]  # a typed search's lowest known figure, for the over-budget note
    budget_must = any(spec["kind"] == "budget" and spec["must"] for spec in pack["criteria"])
    flat_markets = {area_id for area_id, share in house_share.items() if share < HOUSE_MARKET_MIN_SHARE}

    def eligible(result: Mapping[str, Any]) -> bool:
        return not result["excluded"] and result["geographyId"] not in excluded_lsoas \
            and (not in_zones_only or bool(result.get("inZone")))

    def select(values: list, standing: Mapping[int, float]) -> tuple[list, bool, bool]:
        """The first `pool` candidates in the one MCP order (decision.sort_key: tier, budget band, standing, id; a
        typed search: within budget first) over every area, so a within-budget area is never cut for a stretch one;
        whether an area with a known ballpark is over budget, and whether one is within it or a stretch. A budget
        must keeps only the within band (and the unknown one, unverified); a house search skips flat markets. The
        walk stops once `pool` candidates are settled: within budget (typed), else of an earlier tier or within
        budget in the tier being walked."""
        keyed, known_over, known_fits = [], False, False
        settled: dict[tuple, int] = {}
        base = {id(item): _base_key(item, standing) for item in values}  # once per area: England has ~33k
        for result in sorted(values, key=lambda item: base[id(item)]):
            if not eligible(result) or result["geographyId"] in flat_markets:
                continue
            estimate = estimate_for(result["geographyId"])
            fit = estimate["budgetFit"]
            if figures is not None and fit != "unknown" and (
                    cheapest_typed[0] is None or estimate["estimatedPrice"] < cheapest_typed[0]):
                cheapest_typed[0] = estimate["estimatedPrice"]
            if fit == "over":
                known_over = True
            elif fit != "unknown":
                known_fits = True
            band = decision.budget_band(estimate, typed=typed)
            if (fit == "over" and not include_over_budget) or (budget_must and band in ("stretch", "over")):
                continue
            tier, _ = decision.area_tier(result, budget_unknown=budget_must and band == "unknown")
            key = decision.sort_key(tier, band, standing.get(id(result)), result["geographyId"], typed=typed)
            keyed.append((key, result, {**estimate, "budgetBand": band}))
            settled[key[:2]] = settled.get(key[:2], 0) + 1
            walked = base[id(result)][0]
            # Typed, (outside within, tier): a within area walked is settled, as the walk goes tier by tier.
            if sum(count for (first, second), count in settled.items()
                   if (first == 0 if typed else first < walked or (first == walked and second == 0))) >= pool:
                break
        keyed.sort(key=lambda item: item[0])
        return [(result, estimate) for _, result, estimate in keyed[:pool]], known_over, known_fits

    stages("select")
    flat_left_out = sum(1 for result in pack["values"] if result["geographyId"] in flat_markets and eligible(result))
    candidates, known_over, known_fits = select(pack["values"], standing)
    estimate_only = None
    if not candidates:
        # A must place that left no area on routed minutes: bring back the areas out only on a rail or
        # straight-line estimate, as the unknown tier (B1), unless its quick end is over the target (2e).
        estimate_only = _estimate_only_pack(pack, profile, in_zones_only=in_zones_only,
                                            include_over_budget=include_over_budget, estimate_for=estimate_known)
        if estimate_only is not None:
            pack = estimate_only["pack"]
            standing = _standing_scores(pack)
            candidates, known_over, known_fits = select(pack["values"], standing)
    budget_note = None
    if known_over and not known_fits:
        # Every area with a known ballpark is over budget. A missing ballpark
        # (budgetFit "unknown") still scores half a fit and would otherwise win the
        # shortlist; missing data must never lift an area above known data (#216).
        # With include_over_budget the sort key already puts an unknown budget after a known over one (B1).
        if not include_over_budget and not budget_must:
            candidates = [pair for pair in candidates if pair[1]["budgetFit"] != "unknown"]
        budget_note = _over_budget_note(market, bedrooms, max_budget, price, rents,
                                        typed=(property_type, cheapest_typed[0]) if figures is not None else None)
    stages("places")
    places = _places(context, [result["geographyId"] for result, _ in candidates])
    zone_boroughs = _zone_borough_names(context, zones)
    per_lad = None if zones else math.ceil(top_n / 4)

    def pick(pairs: list, count: int = top_n, lad_cap: int | None = per_lad) -> list:
        return _one_per_neighbourhood(pairs, places, count, per_lad=lad_cap, zone_boroughs=list(zone_boroughs.values()))
    catalogue = context.reader.list_metrics(cancel=context.cancel)
    live_failed: set = set()
    stages("live")
    if live_items:
        # Live TfL on: LIVE_CANDIDATES candidates per row, in the order TfL settles them (_live_order), so an area
        # TfL measures over a limit leaves room for the next; one per neighbourhood and per_lad apply to what passes.
        pool = _alternate(*(sorted(candidates, key=lambda pair: _live_order(pair, order, typed=typed,
                                                                            budget_must=budget_must))
                            for order in (standing, _room_under_limits(candidates, live_items))))
        chosen = pick(pool, LIVE_CANDIDATES * top_n, None if per_lad is None else LIVE_CANDIDATES * per_lad)
        # Then the near misses those left out, a row's worth: live_tfl.verify asks them only once the candidates
        # leave the list short of top_n (r5 B3: 11 of 60 passed while Highams Park, 47 modelled, went unasked).
        listed_ids = {result["geographyId"] for result, _ in chosen}
        chosen += pick([pair for pair in pool if pair[0]["geographyId"] not in listed_ids
                        and _live_order(pair, standing, typed=typed, budget_must=budget_must)[0] == 1], top_n, per_lad)
        asked = len(chosen)
        chosen, live_failed, standing = _live_check(context, pack, chosen, live_items, top_n,
                                                    catalogue["productReleaseId"], typed=typed,
                                                    budget_must=budget_must, pick=pick)
    else:
        chosen = pick(candidates)
    stages("areas")
    timed_out = _unscored_places(pack)
    if figures is not None:
        typical = {result["geographyId"]: _with_spread(figures.get(result["geographyId"]),
                                                       figures.rows.get(result["geographyId"]))
                   for result, _ in chosen}
    else:
        typical = (_with_connection(context, lambda connection: repository.typical_prices(
            connection, [result["geographyId"] for result, _ in chosen], property_type)) or {}) \
            if market == "buy" else {}
    areas = [_area_entry(index + 1, result, estimate, places, profile, pack["criteria"],
                         standing=standing.get(id(result)), timed_out=timed_out,
                         typical=typical.get(result["geographyId"]), budget_must=budget_must)
             for index, (result, estimate) in enumerate(chosen)]
    for area in areas:
        if area["geographyId"] in house_share:
            area["houseMarketShare"] = round(house_share[area["geographyId"]], 2)
    if live_items:
        caveats = caveats + _live_caveats(chosen, live_items, top_n, asked)
    _add_nearest_top_schools(context, profile, areas)
    emptied = None if areas else _emptied_by(pack, in_zones_only=in_zones_only,
                                              include_over_budget=include_over_budget, estimate_for=estimate_known,
                                              budget_must=budget_must)
    zeroed = _zeroed_by(areas, pack["criteria"])
    _link_prices(context, areas, property_type)
    stages("levels")

    def fit_class(result: Mapping[str, Any]) -> tuple[str | None, dict]:
        """An area's place in its group's counts (area_levels), on what select() keeps, without reading more sales:
        fit (every must met, within budget), near (unverified or a stretch) or None."""
        if result["excluded"] or result["geographyId"] in excluded_lsoas or result["geographyId"] in flat_markets \
                or _unmeasured_near_miss(result):
            return None, {}
        estimate = estimate_known(result["geographyId"])
        band = decision.budget_band(estimate, typed=typed)
        if (estimate["budgetFit"] == "over" and not include_over_budget) or (budget_must and band in ("stretch", "over")):
            return None, {}
        tier, _ = decision.area_tier(result, budget_unknown=budget_must and band == "unknown")
        return decision.fit_class(tier, band), {**estimate, "budgetBand": band}
    added = area_levels.answer(
        context, pack=pack, standing=standing, fit_class=fit_class,
        in_scope=lambda result: not zones or bool(result.get("inZone")), served=served or scope_module.current(),
        # nearby (v1) compares groups inside and outside the zones without the Where criterion's distance penalty.
        nearby_standing=_standing_scores({**pack, "criteria": [spec for spec in pack["criteria"]
                                                               if spec["kind"] != "where"]})
        if zones and not in_zones_only else None,
        zones=zones, profile=profile, candidates=candidates, areas=areas, top_n=top_n, detail=answer_levels["detail"],
        segment=answer_levels["segment"], house_share=house_share, live_failed=live_failed, catalogue=catalogue,
        places_of=lambda ids: _places(context, ids),
        verify_urls=lambda place: _verify_urls(place, place_items)) if answer_levels is not None else {}
    stages("answer")
    unrouted = _unrouted_left_out(pack, place_items, (served or scope_module.current()).regions
                                  != (coverage.LONDON_REGION,))
    value = {"market": market, "maxBudget": max_budget, "bedrooms": bedrooms,
             "areas": areas, "emptiedBy": emptied, "zeroedBy": zeroed, "rankBasis": "standing",
             "orderedBy": decision.ordered_by(typed),
             "unverifiedMust": sum(1 for area in areas if area.get("tier") == "unverified"),
             "gapLeftOut": gap_left_out,
             "unroutedLeftOut": unrouted,
             **({"zoneCounts": {zone_id: sum(1 for area in areas if area.get("borough") == name)
                                for zone_id, name in zone_boroughs.items()}} if zone_boroughs else {}),
             "profile": profile,
             "criteria": [{key: item[key] for key in ("id", "kind", "priority", "must", "weight")}
                          for item in pack["criteria"]],
             "scoredAreas": pack["scored"], "mapUrl": share_links.map_url(profile),
             "briefUrl": share_links.map_url(profile, areas[0]["geographyId"]) if areas else None,
             # The factor release set behind the match; productReleaseId is the active
             # product release (the contract names match_areas as the only exception). #215.
             "sourceReleaseSet": pack["sourceReleaseSet"], **added}
    fairest = _fairest([result for result in pack["values"] if eligible(result)],
                       _timed({f"place:{item['id']}": item for item in place_items}))
    if fairest is not None:
        value["fairest"] = fairest
    listed = {area["geographyId"] for area in areas}
    chosen = [pair for pair in chosen if pair[0]["geographyId"] in listed]
    components = [{"kind": "match-component", "geographyId": result["geographyId"], **component}
                  for result, _ in chosen if result["geographyId"] in listed for component in result["components"]]
    answer = envelope.wrap(
        value, schema_version=schema_version, release_id=catalogue["productReleaseId"],
        confidence=envelope.combined_confidence(
            envelope.confidence_from_quality(item["quality"]) for item in components) if components else "none",
        evidence=components,
        sources=release_sources(context, _shortlist_releases(pack, chosen), catalogue),
        caveats=caveats + ([budget_note] if budget_note else []) + _emptied_caveats(emptied, bedrooms)
        + _zeroed_caveats(zeroed) + _rent_stale_caveats(areas) + _estimate_only_caveats(estimate_only, areas)
        + _place_caveats(components) + _reach_caveats(context, place_items)
        + _must_status_caveats(areas) + _unrouted_caveats(unrouted, place_items) + _coverage_gap_caveats(areas)
        + _gap_left_out_caveats(gap_left_out, place_items) + _flat_market_caveats(flat_left_out)
        + _timeout_caveats(profile, timed_out)
        + _not_scored_caveats(areas) + _school_rule_caveats(profile) + _top_school_mix_caveats(areas)
        + _custom_caveats(profile) + _quick_caveats(profile) + _type_price_caveats(property_type, type_levels)
        + ([f"Present the areas in the order listed: {decision.ordered_by(typed)} (orderedBy). Standing 0-100 is the "
            "weighted share of the ranked criteria each area beats the others on, so one poor fit costs only its "
            "own weight; score (mapScore) is the map's colour and is not the order."]
           if areas else []))
    return _compact_answer(answer) if answer_levels is not None and answer_levels["detail"] == "compact" else answer


# A place fact on a compact row: enough to quote and check it. get_commute has the journey.
COMPACT_FACT_KEYS = ("value", "unit", "quality", "level", "range", "walkOnMinutes", "verifyUrl", "withinRangeLow")


def _compact_answer(answer: dict) -> dict:
    """find_areas without what repeats: evidence holds every factor again (weights are in value.criteria), and each
    place fact its journey and source text. The sources stay, once, as the data terms ask."""
    named = []
    for area in answer["value"]["areas"]:
        area["links"] = {key: url for key, url in area["links"].items() if key not in ("evidencePack", "map")}
        if area.get("priceFact"):
            area["priceFact"].pop("source", None)  # in the answer's sources
        for factor in area["factors"]:
            fact = factor.get("fact")
            if fact is not None:
                named.append(fact.get("source"))
                factor["fact"] = {key: fact[key] for key in COMPACT_FACT_KEYS if key in fact}
                if fact.get("basis") == "area-matrix":  # which minutes these are, and when
                    factor["fact"].update({key: fact[key] for key in ("basis", "band", "spread") if key in fact})
            factor.pop("priority", None)  # value.criteria has it, and the row's order
            factor.pop("scale", None)
    sources = list(dict.fromkeys(source for source in named if source))
    return {**answer, "evidence": [], "caveats": [*answer["caveats"], *(f"Minutes: {source}." for source in sources)]}


# A house search (house, detached, semi-detached, terraced) keeps areas whose MSOA sold at least this share of houses
# over 36 months (HM Land Registry, area_type_price): a flat market is not a house market (round 4, 2c).
HOUSE_MARKET_MIN_SHARE = 1 / 3


def _house_shares(levels: Mapping[str, Mapping[str, Mapping[str, Any]]]) -> dict[str, float]:
    """LSOA -> its MSOA's house share of house and flat sales over 36 months (type_price_rows' price_sales)."""
    houses, flats = levels.get("house", {}), levels.get("flat", {})
    shares = {}
    for area_id in set(houses) | set(flats):
        house = (houses.get(area_id) or {}).get("price_sales") or 0
        total = house + ((flats.get(area_id) or {}).get("price_sales") or 0)
        if total:
            shares[area_id] = house / total
    return shares


def _flat_market_caveats(count: int) -> list[str]:
    if not count:
        return []
    return [f"{count} flat-dominated area{'s' if count != 1 else ''} left out (houses under a third of sales over "
            "3 years)"]


def _gap_left_out_caveats(gap_left_out: Mapping[str, Mapping[str, Any]],
                          place_items: list[Mapping[str, Any]]) -> list[str]:
    """Per must on a coverage gap: how many areas it left out and the first names (decision.annotate)."""
    labels = {f"place:{item['id']}": item["label"] for item in place_items}
    out = []
    for factor_id, left in gap_left_out.items():
        count, names = left["count"], ", ".join(left["names"])
        out.append(f"{count} area{'s' if count != 1 else ''} left out: the nearest "
                   f"{labels.get(factor_id, factor_id)} we know is over a {decision.CATEGORY_WALK_GAP_MINUTES}-min "
                   f"walk; our place data can miss a venue, pin one with search_places: {names}"
                   f"{', …' if count > len(left['names']) else ''}.")
    return out


def _with_spread(figure: Mapping[str, Any] | None, rows: list[Mapping[str, Any]] | None) -> dict | None:
    """A 12-month figure from one type's row (a flat, or one house type) with that row's middle half (p25, p75)."""
    if not figure or figure.get("windowMonths") != repository.TYPICAL_WINDOW_MONTHS:
        return dict(figure) if figure else None
    codes = repository.TYPE_CODES.get(figure.get("propertyType") or "", ())
    found = [row for row in rows or () if row.get("geography_id") == figure.get("geographyId")
             and row.get("property_type") in codes and row.get("median_price") is not None]
    if len(found) == 1 and found[0].get("p25") and found[0].get("p75"):
        return {**figure, "p25": int(found[0]["p25"]), "p75": int(found[0]["p75"])}
    return dict(figure)


# A typed buy search reads the 12-month sales of at most this many areas, in batches, in shortlist order (about
# 0.6 s per batch); areas past it keep the 36-month figure or the ballpark.
TYPE_FIGURE_BATCH = 500
TYPE_FIGURE_FETCH_MAX = 2000


class _TypeFigures:
    """repository.type_figure per area for a house or flat search: the whole candidate pool is priced before the
    budget filter, its 12-month sales read lazily in batches of the areas that follow in shortlist order."""

    def __init__(self, context: ToolContext, property_type: str, levels: Mapping[str, Mapping[str, dict]],
                 order: list[str]):
        self.context, self.property_type, self.levels, self.order = context, property_type, levels, order
        self.position = {area_id: index for index, area_id in enumerate(order)}
        self.rows: dict[str, list | None] = {}
        self.bare = _bare_figures(levels, property_type, _type_figure(context))

    def get(self, area_id: str, fetch: bool = True) -> dict | None:
        if area_id not in self.rows and fetch and len(self.rows) < TYPE_FIGURE_FETCH_MAX:
            start = self.position.get(area_id, len(self.order))
            batch = [area_id] + [other for other in self.order[start + 1:start + TYPE_FIGURE_BATCH]
                                 if other not in self.rows]
            found = _with_connection(self.context, lambda connection: repository.type_market(connection, batch)) or {}
            self.rows.update({other: found.get(other) for other in batch})
        rows = self.rows.get(area_id)
        if not rows and area_id in self.bare:
            return self.bare[area_id]
        figure = _type_figure(self.context)(rows, self.levels.get(self.property_type, {}).get(area_id),
                                            self.property_type, self.levels.get("flat", {}).get(area_id))
        if not rows:
            self.bare[area_id] = figure
        return figure


# An area without 12-month sales is priced on the 36-month levels alone, which repository.type_price_rows holds per
# release: so its figure is the same in every call (area_levels prices every area in scope, ~33,000 in England).
# Kept per levels object, type and figure function, BARE_FIGURES_HELD at most.
BARE_FIGURES_HELD = 4
_bare_held: "OrderedDict[tuple, tuple[Any, Any, dict]]" = OrderedDict()
_bare_lock = threading.Lock()


def _bare_figures(levels: Mapping[str, Mapping[str, dict]], property_type: str, figure: Any) -> dict:
    own, flat = levels.get(property_type, {}), levels.get("flat", {})
    key = (id(own), id(flat), property_type, figure)
    with _bare_lock:
        held = _bare_held.get(key)
        if held is not None and held[0] is own and held[1] is flat:  # the very objects, never a reused id
            _bare_held.move_to_end(key)
            return held[2]
        memo: dict = {}
        _bare_held[key] = (own, flat, memo)
        while len(_bare_held) > BARE_FIGURES_HELD:
            _bare_held.popitem(last=False)
        return memo


def _type_figure(context: ToolContext):
    """The context's type_figure (WS-C binds the MCP's plausibility guard in toolspec), else repository's own."""
    return getattr(context, "type_figure", None) or repository.type_figure


def _typed_estimate(estimate: dict, figure: Mapping[str, Any] | None, property_type: str,
                    max_budget: int | None) -> dict:
    """estimatedPrice and budgetFit from the type's figure (priceBasis says which), else the £/m² ballpark."""
    if figure is None:
        return {**estimate, "priceBasis": "ballpark-ppm", "homeType": property_type}
    out = {key: value for key, value in estimate.items() if key != "assumedFloorArea"}
    # An implausible figure (type_figure's guard, round 3 row 15) never says within: its budget is unknown.
    low = figure.get("plausibility") == "low"
    return {**out, "estimatedPrice": figure["value"],
            "budgetFit": "unknown" if low else _budget_fit(figure["value"], max_budget),
            "priceBasis": figure["priceBasis"], "homeType": property_type,
            **({"plausibility": figure["plausibility"]} if figure.get("plausibility") else {})}


def _type_figure_for(context: ToolContext, area_id: str, property_type: str,
                     type_rows: list[dict] | None) -> dict | None:
    """One area's figure for the type, as find_areas quotes it (get_area_overview, assess_listing)."""
    levels = _with_connection(context, lambda connection: {
        kind: repository.type_price_rows(connection, kind, area_ids=[area_id])
        for kind in {property_type, "flat"}}) or {}
    return _type_figure(context)(type_rows, levels.get(property_type, {}).get(area_id), property_type,
                                 levels.get("flat", {}).get(area_id))


def _verify_urls(place: Mapping[str, Any], place_items: list[Mapping[str, Any]]) -> dict:
    """A standout's primary-source links (area_levels): police.uk around its point, TfL for each pinned trip."""
    center = place.get("center")
    if not center:
        return {}
    urls = {"cr": facts.crime_verify_url(center[1], center[0], None)} \
        if getattr(facts, "crime_verify_url", None) is not None else {}
    for item in place_items:
        target = item.get("target") or {}
        if target.get("kind") == "point" and item.get("mode") == "transit":
            urls[item["id"]] = facts.tfl_verify_url((center[1], center[0]), (target["latitude"], target["longitude"]))
    return urls


def _component_must_status(component: Mapping[str, Any]) -> str | None:
    """A must component's mustStatus (decision.must_status): met, unknown (the unverified tier: an estimate, a
    coverage gap, National Rail beside the routed lines, or modelled minutes inside the margin) or failed."""
    status, _ = decision.must_status(component)
    return decision.MUST_STATUS[status] if status else None


def _base_key(result: Mapping[str, Any], standing: Mapping[int, float]) -> tuple:
    """The order before the budget is read: tier on the musts, then standing, then id (decision.sort_key)."""
    key = decision.sort_key(decision.area_tier(result)[0], "within", standing.get(id(result)), result["geographyId"])
    return key[0], key[2], key[3]


# Stage 2 (docs/architecture/mcp-decision-layer.md §6), CLOSE_KNIT_LIVE_TFL: every row find_areas shows with a pinned
# transit place is measured with TfL's Journey Planner first (live_tfl.verify), the same journey get_commute reports.
# Candidates per row asked at most, and how far over a must's limit the model may be for TfL to decide.
LIVE_CANDIDATES = 3
LIVE_NEAR_MISS_RATIO = 1.3
LIVE_UNAVAILABLE = "TfL check unavailable; minutes are modelled."


def _live_items(place_items: list[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    """The pinned transit places the live check measures, by factor id; {} while CLOSE_KNIT_LIVE_TFL is off."""
    if not live_tfl.enabled():
        return {}
    return {f"place:{item['id']}": item for item in place_items
            if item["target"]["kind"] == "point" and item["mode"] == "transit"}


def _near_miss(component: Mapping[str, Any]) -> bool:
    """A must's modelled or estimated minutes over its limit but within LIVE_NEAR_MISS_RATIO of it: the route model
    can be slow on a line (Highams Park: 47 modelled, TfL 40 to Liverpool Street), so TfL decides."""
    target, minutes = component.get("targetMinutes"), component.get("rawValue")
    return decision.fact_quality(component) in ("modelled", "estimate") and not component.get("coverageGap") \
        and target is not None and minutes is not None and minutes <= target * LIVE_NEAR_MISS_RATIO


# Reasons a must is unverified that a TfL answer settles: the live check asks those areas with the met ones. A near
# miss is asked next (r5 KX 25: TfL put 9 in 10 of them over), then a rail or straight-line estimate (r5 family: TfL
# 10-30 min over every one it asked).
LIVE_SETTLES = {"modelled-inside-margin", "within-range-low", "national-rail-mixed", "national-rail-not-modelled"}


def _live_order(pair: tuple, standing: Mapping[int, float], *, typed: bool, budget_must: bool) -> tuple:
    """The order the live check asks in: met on the model or unverified only for reasons TfL settles (LIVE_SETTLES)
    first, near misses next, the rest last; decision.sort_key within each, so the model's margin never decides."""
    result, estimate = pair
    band = estimate["budgetBand"]
    tier, reasons = decision.area_tier(result, budget_unknown=budget_must and band == "unknown")
    group = 0 if tier in (None, "met") or (tier == "unverified" and set(reasons) <= LIVE_SETTLES) else \
        1 if reasons == ["live-near-miss"] else 2
    return (group, *decision.sort_key("met" if group == 0 else tier, band, standing.get(id(result)),
                                      result["geographyId"], typed=typed))


def _room_under_limits(candidates: list, live_items: Mapping[str, Mapping]) -> dict[int, float]:
    """Each candidate's minutes to spare at its tightest live limit, in the shape of _standing_scores."""
    room = {}
    for result, _ in candidates:
        spare = [component["targetMinutes"] - component["rawValue"] for component in result["components"]
                 if component["factorId"] in live_items and component.get("targetMinutes") is not None
                 and component.get("rawValue") is not None]
        if spare:
            room[id(result)] = float(min(spare))
    return room


def _alternate(first: list, second: list) -> list:
    """Both orders in turn, each area once. By standing alone the areas right at a limit, which TfL mostly rejects,
    take every question; by room alone the list would hold only the nearest areas."""
    seen, out = set(), []
    for pair in (pair for both in zip(first, second) for pair in both):
        if id(pair[0]) not in seen:
            seen.add(id(pair[0]))
            out.append(pair)
    return out


def _with_live_near_misses(pack: Mapping[str, Any], profile: Mapping[str, Any],
                           live_items: Mapping[str, Mapping[str, Any]]) -> Mapping[str, Any]:
    """The pack with the areas out only for a near miss (_near_miss) on a live must brought back as unverified
    (liveNearMiss): candidates for the live check, kept only once TfL measures them within the limit."""
    musts = [factor_id for factor_id, item in live_items.items()
             if item.get("must") and item.get("targetMinutes") is not None]
    if not musts:
        return pack
    out_before = {result["geographyId"]: result for result in pack["values"] if result["excluded"]}
    relaxed = match_model.relax(pack, musts, profile)
    near = 0
    for result in relaxed["values"]:
        before = out_before.get(result["geographyId"])
        if before is None or result["excluded"]:
            continue
        components = [next((c for c in result["components"] if c["factorId"] == factor_id), None)
                      for factor_id in musts]
        failing = [c for c in components if c is not None and decision.place_status(c)[0] == "failed"]
        if None in components or not all(_near_miss(c) for c in failing):
            result.update(excluded=True, score=None, unmetLimits=before.get("unmetLimits", []))
            continue
        result["components"] = [{**c, "liveNearMiss": True} if any(c is f for f in failing) else c
                                for c in result["components"]]
        near += 1
    if not near:
        return pack
    relaxed["scored"] = sum(1 for result in relaxed["values"] if match_model.is_scored(result))
    return relaxed


def _unmeasured_near_miss(result: Mapping[str, Any]) -> bool:
    return any(c.get("liveNearMiss") and decision.fact_quality(c) != "measured" for c in result["components"])


def _live_check(context: ToolContext, pack: Mapping[str, Any], chosen: list, live_items: Mapping[str, Mapping],
                top_n: int, release_id: str, *, typed: bool, budget_must: bool,
                pick=lambda pairs: pairs) -> tuple[list, set, dict]:
    """Measure the candidates in order until top_n pass (live_tfl.verify) and judge them on TfL's minutes: a must
    measured over its limit leaves the list, a ranked place measured over its limit is demoted (standing recounted on
    the measured minutes), and a place TfL gave no answer for stays modelled with liveUnavailable (never met). A near
    miss left unmeasured leaves; an unasked candidate fills in only while fewer than top_n passed. `pick` keeps the
    list varied (one per neighbourhood, per_lad) over what passes. (chosen in order, the area ids that failed a must,
    the new standing.)"""
    ids = [result["geographyId"] for result, _ in chosen]
    by_id = {pair[0]["geographyId"]: pair for pair in chosen}
    measured = _live_measure(context, ids, live_items, top_n, release_id,
                             count=lambda passed: len(pick([by_id[area_id] for area_id in passed]))) or {}
    specs = {spec["id"]: spec for spec in pack["criteria"]}
    for result, _ in chosen:
        found = measured.get(result["geographyId"]) or {}
        for component in result["components"]:
            item = live_items.get(component["factorId"])
            if item is None:
                continue
            fact = found.get(item["id"]) or found.get(component["factorId"])
            if isinstance(fact, Mapping) and fact.get("quality") == "measured" and fact.get("value") is not None:
                _apply_measured(component, fact, specs[component["factorId"]])
            else:
                component["liveUnavailable"] = True
                answer_cache.spoil()
                component["rowFact"] = {**(component.get("rowFact") or {}), "caveat": live_tfl.FALLBACK_CAVEAT}
        if found:
            # The score shown is the model's on TfL's minutes too, not the modelled ones it replaced.
            match_model.rescore(result, pack["criteria"])
    standing = _standing_scores(pack)
    passed = sum(1 for result, _ in chosen if result["geographyId"] in measured and _live_passes(result, live_items))
    kept, failed = [], set()
    for result, estimate in chosen:
        if _unmeasured_near_miss(result):
            continue
        if decision.area_tier(result)[0] == "failed":
            failed.add(result["geographyId"])
            continue
        if result["geographyId"] not in measured and passed >= top_n:
            continue
        kept.append((result, estimate))

    def key(pair: tuple) -> tuple:
        result, estimate = pair
        band = estimate["budgetBand"]
        tier, _ = decision.area_tier(result, budget_unknown=budget_must and band == "unknown")
        order = decision.sort_key(tier, band, standing.get(id(result)), result["geographyId"], typed=typed)
        # After the rows TfL keeps in range (a typed search's within-budget rows first still).
        beyond = _beyond_soft_edge(result, live_items)
        return (order[0], beyond, *order[1:]) if typed else (beyond, *order)
    kept.sort(key=key)
    return pick(kept)[:top_n], failed, standing


def _beyond_soft_edge(result: Mapping[str, Any], live_items: Mapping[str, Mapping]) -> bool:
    """A ranked live place TfL measured beyond its soft edge (no fit left, match_model's "out"): r5 L-live-soft's
    Bexley rows at 60-65 min against a 40 min Canary Wharf, kept in the top 5 by their low crime."""
    return any(component["factorId"] in live_items and not component.get("must") and component.get("fit") == 0
               and decision.fact_quality(component) == "measured" for component in result["components"])


def _live_measure(context: ToolContext, area_ids: list[str], live_items: Mapping[str, Mapping], top_n: int,
                  release_id: str, count=None) -> Mapping | None:
    """live_tfl.verify for the candidates' pinned transit places: {area id: {place id: fact}}, None on a failure."""
    if not area_ids or getattr(context.reader, "_connect", None) is None:
        return None

    def read(connection: Any) -> Mapping | None:
        network = commute.active_network(connection)
        return live_tfl.verify(connection, network, release_id, area_ids, list(live_items.values()), top_n,
                               max_areas=len(area_ids), count=count) if network else None
    measured = _with_connection(context, read)
    return measured if isinstance(measured, Mapping) else None


def _apply_measured(component: dict, fact: Mapping[str, Any], spec: Mapping[str, Any]) -> None:
    """A place component on TfL's measured minutes: the row's fact, its value and its fit by the criterion's own
    edge (match_model), so standing and the must read the journey get_commute reports."""
    value = fact["value"]
    fit = 0.0 if value > match_model.PLACE_CEILING_MINUTES else \
        match_model.range_fit(value, None, spec["max"], None, spec["softMax"])
    for key in ("liveNearMiss", "liveUnavailable", "nationalRailMixed", "nationalRailNotModelled",
                "nationalRailEstimate", "basis", "withinRangeLow"):
        component.pop(key, None)
    component.update(rawValue=value, rowFact=dict(fact), fit=fit, fitKind=match_model.fit_kind(fit),
                     utility=round(fit * 100, 6), contribution=round((spec.get("weight") or 0) * fit, 6),
                     verified=True)


def _live_passes(result: Mapping[str, Any], live_items: Mapping[str, Mapping]) -> bool:
    """live_tfl.passes on the components: every live must measured within, no live place measured over."""
    for component in result["components"]:
        if component["factorId"] not in live_items:
            continue
        measured = decision.fact_quality(component) == "measured"
        target = component.get("targetMinutes")
        if component.get("must") and not measured:
            return False
        if measured and target is not None and component["rawValue"] > target:
            return False
    return True


def _live_caveats(chosen: list, live_items: Mapping[str, Mapping], top_n: int, asked: int) -> list[str]:
    unmeasured = sum(1 for result, _ in chosen if any(
        c.get("liveUnavailable") for c in result["components"] if c["factorId"] in live_items))
    short = [(f"TfL Journey Planner was asked about the best {asked} candidates and {len(chosen)} pass every limit "
              "on its minutes, so the list is shorter than top_n: loosen a commute limit, or widen the area, to see "
              "more.")] if len(chosen) < top_n and not unmeasured else []
    if not unmeasured:
        return short
    return [(f"{LIVE_UNAVAILABLE[:-1]} for {unmeasured} of {len(chosen)} listed area(s) (TfL gave no answer, or the "
             "area is outside London): a must on them is unverified, never met, until get_commute or fact.verifyUrl "
             "checks it.")]


def _unrouted_left_out(pack: Mapping[str, Any], place_items: list[Mapping[str, Any]], beyond_london: bool) -> int:
    """Areas a must on a routed place left out for having no routed minutes: outside the London routing (B1)."""
    if not beyond_london:
        return 0
    missing = {f"place:{item['id']}:missing" for item in place_items
               if item.get("must") and item["target"]["kind"] in ("point", "any-of")}
    return sum(1 for result in pack["values"] if missing & set(result.get("unmetLimits") or ()))


def _unrouted_caveats(count: int, place_items: list[Mapping[str, Any]]) -> list[str]:
    if not count:
        return []
    labels = ", ".join(f"'{item['label']}'" for item in place_items
                       if item.get("must") and item["target"]["kind"] in ("point", "any-of"))
    return [f"{count} area{'s' if count != 1 else ''} outside London had no routed minutes and were left out by "
            f"the must {labels}: the search covered them, the commute must did not. Drop must to rank them on a "
            "straight-line estimate."]


def _coverage_gap_caveats(areas: list[Mapping[str, Any]]) -> list[str]:
    gaps = sorted({factor["factorId"] for area in areas for factor in area["factors"] if factor.get("coverageGap")})
    if not gaps:
        return []
    count = sum(1 for area in areas if any(factor.get("coverageGap") for factor in area["factors"]))
    return [f"coverageGap ({', '.join(gaps)}): for {count} listed area(s) the nearest place found is over a "
            f"{decision.CATEGORY_WALK_GAP_MINUTES}-minute walk, likely a gap in the OpenStreetMap data rather than "
            "the distance; it counts as missing in standing (a must on it leaves the area out). Check on a map."]


def _estimate_only_pack(pack: Mapping[str, Any], profile: Mapping[str, Any], *, in_zones_only: bool,
                        include_over_budget: bool, estimate_for) -> dict | None:
    """When a must place emptied the shortlist: the pack with that must relaxed (match_model.relax), keeping out
    every area that fails it on routed minutes or has no minutes, so only the estimate-only areas come back."""
    emptied = _emptied_by(pack, in_zones_only=in_zones_only, include_over_budget=include_over_budget,
                          estimate_for=estimate_for)
    if not emptied or emptied["kind"] != "must" or not emptied["constraint"].startswith("place:"):
        return None
    constraint = emptied["constraint"]
    relaxed = match_model.relax(pack, [constraint], profile)
    kept = 0
    for result in relaxed["values"]:
        component = next((c for c in result["components"] if c["factorId"] == constraint), None)
        if component is None or component.get("coverageGap") or _component_must_status(component) != "unknown":
            result["excluded"] = True  # a gap stays out (round 4, 2e): gapLeftOut names it
        elif not result["excluded"]:
            kept += 1
    relaxed["scored"] = sum(1 for result in relaxed["values"] if match_model.is_scored(result))
    return {"pack": relaxed, "constraint": constraint, "areas": kept} if kept else None


def _estimate_only_caveats(estimate_only: Mapping[str, Any] | None, areas: list[Mapping[str, Any]]) -> list[str]:
    if not estimate_only or not areas:
        return []
    return [f"No area meets the must '{estimate_only['constraint']}' on routed minutes; the areas listed are out "
            "only on a rail or straight-line estimate (mustStatus unknown), so the real journey may still fit."]


def _must_status_caveats(areas: list[Mapping[str, Any]]) -> list[str]:
    if not any(area.get("mustStatus") == "unknown" for area in areas):
        return []
    return ["mustStatus unknown: the must rests on a rail or straight-line estimate, not a routed journey, so these "
            "areas rank after the verified ones and their score is capped below them. Check the train time "
            "door-to-door on the web (National Rail or TfL Journey Planner) before relying on it."]


def _over_budget_note(market: str, bedrooms: int | None, max_budget: int,
                      price: Mapping[str, float], rents: Mapping[str, Mapping[str, Any]],
                      typed: tuple[str, int | None] | None = None) -> str | None:
    """The #216 caveat: no known ballpark fits the budget, naming the cheapest known figure (a typed search: the
    lowest of the type's figures it read, the estimatedPrice the budget filter used)."""
    if typed is not None:
        kind, cheapest = typed
        if cheapest is None:
            return None
        return (f"No area's {kind} price (estimatedPrice, priceBasis says which) is within £{max_budget:,}; "
                f"the cheapest known is £{int(cheapest):,}.")
    if market == "rent":
        cheapest = min((int(row["raw_value"]) for row in rents.values()), default=None)
        if cheapest is None:
            return None
        rooms = f"{bedrooms}-bed" if bedrooms else "studio"
        return (f"No borough's average {rooms} rent is within £{max_budget:,}/month; "
                f"the cheapest known average is £{cheapest:,}/month.")
    cheapest = min((level * TYPICAL_FLOOR_AREA.get(bedrooms or 2, 160)
                    for level in price.values()), default=None)
    if cheapest is None:
        return None
    return (f"No area's ballpark price is within £{max_budget:,}; "
            f"the cheapest known ballpark is £{int(round(cheapest, -3)):,}.")


def _emptied_by(pack: Mapping[str, Any], *, in_zones_only: bool, include_over_budget: bool,
                estimate_for, budget_must: bool = False) -> dict | None:
    """The first constraint that left no area, applied in the shortlist's own order: each must
    criterion, then the exclude list, the zones and the budget; with the count before it (#242)."""
    def meets(limit: str):
        return lambda result: limit not in {limit_id(code) for code in result.get("unmetLimits", [])}

    steps = [(spec["id"], "must", meets(spec["id"])) for spec in pack["criteria"] if spec["must"]]
    steps.append(("exclude_area_ids", "exclude", meets("mark")))
    if in_zones_only:
        steps.append(("only_in_zones", "zone", lambda result: bool(result.get("inZone"))))
    if not include_over_budget:
        steps.append(("budget", "budget", lambda result: estimate_for(result["geographyId"])["budgetFit"] != "over"))
    if budget_must:
        steps.append(("budget", "budget", lambda result: decision.budget_band(
            estimate_for(result["geographyId"]), typed="homeType" in estimate_for(result["geographyId"]))
            not in ("stretch", "over")))
    remaining = list(pack["values"])
    for constraint, kind, keep in steps:
        kept = [result for result in remaining if keep(result)]
        if remaining and not kept:
            return {"constraint": constraint, "kind": kind, "areasBefore": len(remaining)}
        remaining = kept
    return None


def _emptied_caveats(emptied: Mapping[str, Any] | None, bedrooms: int) -> list[str]:
    if not emptied:
        return []
    count, constraint = emptied["areasBefore"], emptied["constraint"]
    areas = f"the last {count} areas" if count != 1 else "the last area"
    if emptied["kind"] == "must":
        return [f"No areas are left: the must filter '{constraint}' ruled out {areas}; relax it or drop must."]
    if emptied["kind"] == "exclude":
        return [f"No areas are left: exclude_area_ids ruled out {areas}."]
    if emptied["kind"] == "zone":
        return [f"No areas are left: only_in_zones ruled out {areas}; pass only_in_zones=false to rank "
                "nearby areas too."]
    return [f"No areas are left: every one of the {count} remaining areas looks over budget for {bedrooms} "
            "bedrooms; raise max_budget or pass include_over_budget=true to see them."]


def _quick_caveats(profile: Mapping[str, Any]) -> list[str]:
    criteria = [item for item in match_model.as_v2(profile)["criteria"] if item["kind"] == "range"]
    layers = {item["layer"] for item in criteria}
    factors = {match_model.LAYER_FACTORS.get(layer) for layer in layers}
    return [QUICK_CAVEATS[key] for key in QUICK_CAVEATS if key in factors or key in layers]


def _criteria(profile: Mapping[str, Any], kind: str) -> list[dict]:
    return [item for item in match_model.as_v2(profile)["criteria"] if item["kind"] == kind]


def _shortlist_releases(pack: Mapping[str, Any], chosen: list) -> list[str]:
    """The match pack's releases plus the rent release behind any rent ballpark (read even when
    affordability is not one of the priorities, so it is not always in the pack)."""
    releases = [release for release in pack["sourceReleaseSet"].split("+") if release]
    rents = {estimate["estimatedRent"]["sourceVersion"] for _, estimate in chosen if estimate.get("estimatedRent")}
    return releases + sorted(rents - set(releases))


def _school_rule_caveats(profile: Mapping[str, Any]) -> list[str]:
    kinds = {place["target"]["kind"] for place in _criteria(profile, "place")}
    good = (["Good primaries count state primaries within 1.5 km in England's top 25% for KS2 results (DfE, latest "
             "year), not Ofsted grades. Living nearby is not a place: admission follows each school's criteria."]
            if _weighs_good_primaries(profile) else [])
    return good + _school_place_caveats(kinds)


def _scores_schools(profile: Mapping[str, Any]) -> bool:
    return _weighs_good_primaries(profile) or any(place["target"]["kind"] in ("school", "school-filter")
                                                  for place in _criteria(profile, "place"))


def _weighs_good_primaries(profile: Mapping[str, Any]) -> bool:
    return any(item["layer"] == GOOD_PRIMARIES_LAYER for item in _criteria(profile, "range"))


def _school_place_caveats(kinds: set[str]) -> list[str]:
    if "school-filter" in kinds and "school" not in kinds:
        return ["'Near a school like this' takes the nearest school matching the filter (DfE and Ofsted open data, "
                "latest published year per school; schools without the measure never count). Living nearby is "
                "not a place: grammar schools admit by exam, faith schools by their own criteria, others by "
                "distance that changes every year."]
    if "school" not in kinds:
        return []
    return ["'Near a top school' ranks each region's state schools by published results (GCSE grade 5+ in English and "
            "maths; SATs expected standard for primaries; Progress 8 when the rule asks for it, latest published "
            "year 2023/24). Living nearby is not a place: grammar schools admit by "
            "exam, faith schools by their own criteria, others by distance that changes every year."]


def _top_school_mix_caveats(areas: list[Mapping[str, Any]]) -> list[str]:
    """Count the kinds of school a top_school rule found (each once): a grammar, a single-sex or a faith school can
    be near and still give this family no place, and the rule's results partly reflect who they admit."""
    schools = {school["urn"]: school for area in areas if (school := area.get("nearestTopSchool"))}
    counts = ((sum(1 for school in schools.values() if school.get("selective")), "selective"),
              (sum(1 for school in schools.values() if school.get("gender") in ("girls", "boys")), "single-sex"),
              (sum(1 for school in schools.values() if school.get("faith")), "faith"))
    found = [f"{count} {kind}" for count, kind in counts if count]
    if not found:
        return []
    return [f"Of the {len(schools)} top schools nearest these areas: {', '.join(found)} (nearestTopSchool says which). "
            "Selective schools admit by exam and faith schools by their own criteria, so nearness may give no place, "
            "and a single-sex school suits only one child. To leave them out set school_selective: false or "
            "school_gender on this place, or use places=[{school: {filter: {phases, gender: 'mixed', faith: 'none', "
            "measure}}}] (the filter has no selective option)."]


def _custom_caveats(profile: Mapping[str, Any]) -> list[str]:
    if not _criteria(profile, "custom"):
        return []
    return [custom_criteria.PLACES_NOT_PEOPLE + " Custom criteria are scored by the area's percentile within its "
            "region (places on the map inside the neighbourhood's boundary, so a café across the road may count for "
            "the neighbouring area)."]


def _list_custom_presets(context: ToolContext, args: "NoPresetArguments") -> dict:
    data = custom_criteria.presets()
    value = [{"id": p["criterion"]["id"], "label": p["criterion"]["label"], "description": p["description"],
              "direction": p["direction"], "formula": p["criterion"]["formula"], "criterion": p["criterion"],
              "mapUrl": share_links.custom_map_url(share_links.FRESH_PROFILE, p["criterion"]["id"])}
             for p in data["presets"]]
    return envelope.wrap(value, schema_version="tool-custom-presets.v1", release_id="custom-criterion-presets",
                         confidence="high", sources=[_osm_place_source()], caveats=data["caveats"])


def _evaluate_custom_criterion(context: ToolContext, args: EvaluateCustomInput) -> dict:
    definition, suggested = _custom_criterion(args.preset_id, args.criterion)
    direction = args.direction or suggested
    # The reader's own connection factory: the criterion is evaluated like any other evidence read.
    titles = repository.area_titles()
    with context.reader._connect() as connection:
        # strict_shares: a share on too few places reads null and unranked here; the map keeps its value (WS3).
        pack = custom_criteria.evaluate(connection, definition, titles=titles, cancel=context.cancel, strict_shares=True)
    values = {entry["geographyId"]: entry for entry in pack["values"]}
    # No place matched (a typo'd tag value, say): every area is 0, so there is no best or worst (#222).
    matched = pack["summary"]["places"] > 0
    best, worst = (pack["summary"]["top"], pack["summary"]["bottom"]) if matched else ([], [])
    region = None
    if matched and args.area_ids:
        # Best and worst of the first requested area's region, not of all England.
        region_map = _with_connection(context, regions.area_regions_on) or {}
        region = region_map.get(args.area_ids[0])
        if region:
            best, worst = _region_ends([item for item in pack["values"] if region_map.get(item["geographyId"]) == region
                                        and item.get("value") is not None], definition["formula"])
    if direction == "lower":
        best, worst = worst, best
    # Requested areas: the pack's rows carry no name, so names come from the area lookup; ids the
    # release does not know are reported, never dropped (#243).
    known = [area_id for area_id in args.area_ids if area_id in values]
    unknown = [area_id for area_id in args.area_ids if area_id not in values]
    names = {area_id: place.get("name") for area_id, place in _places(context, known).items()}

    profile = {"schemaVersion": match_model.SCHEMA_V2, "market": "buy",
               "targetBudget": share_links.FRESH_PROFILE["targetBudget"],
               "maximumBudget": share_links.FRESH_PROFILE["maximumBudget"], "bedrooms": 2,
               "criteria": [{"kind": "custom", "criterion": {k: v for k, v in definition.items() if k != "schemaVersion"},
                             "direction": direction, "must": False}]}

    def entry(item: Mapping[str, Any]) -> dict:
        area_id = item["geographyId"]
        return {"geographyId": area_id, "name": item.get("name") or names.get(area_id), "title": titles.get(area_id),
                "value": item["value"], "regionPercentile": item["percentile"], "counts": item["counts"],
                # A share's places at the level its value came from (its MSOA's when the LSOA has too few).
                **({"sample": item.get("sample")} if definition["formula"] == "share" else {}),
                "links": {"area": share_links.area_url(area_id),
                          "map": _custom_area_map_url(profile, definition["id"], area_id)}}
    areas = [entry(values[area_id]) for area_id in known]
    caveats = list(pack["caveats"])
    if not matched:
        caveats.append(f"No place on the map matches this criterion ({_tag_summary(definition)}); check the tag "
                       "values, every area counts 0.")
    if unknown:
        caveats.append(f"Unknown area ids left out of areas: {', '.join(unknown)} (pass LSOA ids from search_places).")
    value = {"criterion": pack["criterion"], "direction": direction, "unit": pack["unit"], "legend": pack["legend"],
             "bestWorstRegion": region,
             "areasEvaluated": pack["summary"]["areas"] if matched else 0,
             "regionMedian": pack["summary"]["regionMedian"] if matched else None,
             "best": [entry(item) for item in best[:args.top_n]], "worst": [entry(item) for item in worst[:args.top_n]],
             "areas": areas, "unknownAreaIds": unknown, "mapUrl": share_links.custom_map_url(profile, definition["id"])}
    sources = release_sources(context, [source["id"] for source in pack["sources"]])
    # The place table's own credit (OSM/FSA/Overture/Foursquare) travels with the pack;
    # keep what the release table does not record. #215.
    credits = {source["id"]: source for source in pack["sources"]}
    for row in sources:
        credit = credits.get(row["release"], {})
        for key, field in (("sourceName", "name"), ("sourceUrl", "url"), ("attribution", "attribution")):
            if credit.get(field) is not None:
                row.setdefault(key, credit[field])
    return envelope.wrap(
        value, schema_version="tool-evaluate-custom-criterion.v1", release_id=pack["productReleaseId"],
        confidence="medium" if matched and pack["summary"]["areas"] else "none",
        sources=sources,
        caveats=caveats + ["best/worst follow the direction asked (lower = least of it); mapUrl opens the "
                           "criterion on its own: find_areas(custom=[…]) weighs it with the budget and priorities."])


def _region_ends(present: list[Mapping[str, Any]], formula: str) -> tuple[list, list]:
    """Top and bottom of one region's areas, in custom_criteria.evaluate's own order (percentiles are regional)."""
    sign = -1 if formula == "nearest" else 1
    top = sorted(present, key=lambda e: (-e["percentile"], -sign * e["value"], -sum(e["counts"].values()), e["geographyId"]))
    bottom = sorted(present, key=lambda e: (e["percentile"], sign * e["value"], -sum(e["counts"].values()), e["geographyId"]))
    return top[:5], bottom[:5]


def _custom_area_map_url(profile: Mapping[str, Any], criterion_id: str, area_id: str) -> str:
    """The map coloured by the criterion (layer custom:<id>) with the area selected."""
    url = share_links.custom_map_url(profile, criterion_id)
    base, hash_mark, fragment = url.partition("#")
    return f"{base}&selected={quote(area_id, safe=':')}{hash_mark}{fragment}"


def _tag_summary(definition: Mapping[str, Any]) -> str:
    """The criterion's tags in OSM form ("amenity=cafe, cuisine=kebab") for a caveat."""
    tags = [f"{key}={'|'.join(value) if isinstance(value, list) else value}"
            for place_set in definition["sets"].values() for matcher in place_set["any"]
            for key, value in matcher.items()]
    return ", ".join(tags[:6]) + (", …" if len(tags) > 6 else "")


def _place_caveats(components: list[Mapping[str, Any]]) -> list[str]:
    """Say where the minutes to the user's places come from: routed, estimated, or both."""
    qualities = {component["quality"] for component in components if component["factorId"].startswith("place:")
                 and (component.get("rowFact") or {}).get("basis") != "area-matrix"}  # _reach_caveats says how
    caveats = []
    if "observed" in qualities:
        caveats.append("Minutes to places near a commute hub are door-to-door from our route planner (weekday "
                       "08:00-09:00 on TfL timetables, Powered by TfL Open Data); get_commute shows the line and changes.")
    if qualities - {"observed"}:
        caveats.append("Minutes to other places are straight-line estimates (the nearest of a kind is walked, cycled or "
                       "driven; car at a typical morning-traffic speed, no parking): good for screening, not a journey plan.")
    places = [component for component in components if component["factorId"].startswith("place:")]
    if any(component.get("nationalRailEstimate") or component.get("nationalRailNotModelled") for component in places):
        caveats.append("Areas served by National Rail only: minutes are a rail estimate (National Rail not in the "
                       "timetable data); check the train. Transit minutes are the quicker of bus and TfL services "
                       "and that estimate (the walk to the station, a wait and the line at 40 km/h); a limit is "
                       "judged on that number and an area kept on an estimate says verified: false.")
    unverified = {component["geographyId"] for component in places if component.get("must") and (
        component.get("verified") is False or component.get("quality") == "fallback")}
    if unverified:
        caveats.append(f"For {len(unverified)} listed area(s) the must was applied to a straight-line estimate "
                       "(verified: false): must applied to a straight-line estimate, so check the journey with "
                       "get_commute or a journey planner before relying on it.")
    modelled = {component["geographyId"] for component in places if component.get("must") and set(
        decision.place_status(component)[1]) & {"modelled-inside-margin", "national-rail-mixed",
                                                "national-rail-not-modelled", "live-unavailable"}}
    if modelled:
        caveats.append(f"For {len(modelled)} listed area(s) the must rests on modelled minutes (tier unverified, "
                       "reasons modelled-inside-margin, national-rail-mixed or national-rail-not-modelled): the route "
                       "model's median plus its "
                       "margin goes past the limit, or the area also has National Rail it does not model. Open the "
                       "factor's fact.verifyUrl (TfL Journey Planner, weekday 08:30) before calling the must met.")
    maybe = {component["geographyId"] for component in places if component.get("must") and
             "within-range-low" in decision.place_status(component)[1]}
    if maybe:
        caveats.append(f"For {len(maybe)} listed area(s) the must may be within (tier unverified, reason "
                       "within-range-low, fact.withinRangeLow): the route model's median is over the limit but its "
                       "quick end is inside it; check fact.verifyUrl before calling the must met or failed.")
    return caveats


def _reach_caveats(context: ToolContext, place_items: list[Mapping[str, Any]]) -> list[str]:
    """How the area matrix made these minutes, and what became of a time band."""
    return context.reader.reach_caveats(place_items, cancel=context.cancel) if reach.may_matter(place_items) else []


class CommuteInput(StrictInput):
    area_id: str = Field(pattern=LSOA_ID_PATTERN, description="[id] The neighbourhood (LSOA) to travel from.")
    places: list[PlaceInput] = Field(min_length=1, max_length=8, description=(
        "[input value] Pinned places to reach: latitude/longitude, or center [longitude, latitude] from search_places."))


def commute_confidence(payload: Mapping[str, Any]) -> str:
    """The commute tool's confidence: none without a network, or with every place outside London and no estimate;
    low where National Rail is the area's railway but is not modelled, a place's own mode is over the matrix cap,
    some (or all, estimated) places are outside London, or a place's minutes are an estimate."""
    if not payload["network"]:
        return "none"
    if payload.get("outsideLondon") == "all" and not any(entry.get("estimate") for entry in payload.get("places") or ()):
        return "none"
    if payload.get("nationalRailNotModelled") or payload.get("capped") or payload.get("outsideLondon") \
            or any(place.get("estimate") or (place.get("reach") or {}).get("weak")
                   for place in payload.get("places") or []):
        return "low"
    return "high"


def _without_coordinates(value: Any) -> Any:
    """The MCP commute answer without route geometry: no `coordinates` anywhere, each path kept as its km (the
    REST route keeps the lines for the map)."""
    if isinstance(value, dict):
        return {key: ({mode: {k: v for k, v in path.items() if k != "coordinates"} for mode, path in item.items()}
                      if key == "paths" and isinstance(item, dict) else _without_coordinates(item))
                for key, item in value.items() if key != "coordinates"}
    if isinstance(value, list):
        return [_without_coordinates(item) for item in value]
    return value


def _get_commute(context: ToolContext, args: CommuteInput) -> dict:
    places = []
    for item in args.places:
        places.append(_place(item, {place["id"] for place in places}))
    payload = context.reader.get_commute(args.area_id, places, cancel=context.cancel)
    timetable = payload["network"]["timetable_source_release_id"] if payload["network"] else None
    # googleMapsUrl is Google's own route for the user to open (its time, not ours); the embed frame is the site's.
    value = _without_coordinates([{key: item for key, item in place.items() if key != "googleEmbedUrl"}
                                  for place in payload["places"]])
    center = _places(context, [args.area_id]).get(args.area_id, {}).get("center")
    targets = {place["id"]: place for place in places}
    for entry in value:
        _commute_facts(entry, center, targets.get(entry.get("placeId")), timetable)
    return envelope.wrap(
        value, schema_version="tool-commute.v1", release_id=payload["productReleaseId"],
        confidence=commute_confidence(payload),
        sources=release_sources(context, [timetable] if timetable else []),
        caveats=payload["caveats"])


def _commute_facts(entry: dict, center: list | None, place: Mapping[str, Any] | None, timetable: str | None) -> None:
    """A fact beside each mode's minutes (the keys it had stay): modelled from the route matrix, estimate for a
    straight-line one, unknown when untimed; a mode's own quality (a live check) wins. Transit and rail carry a TfL
    journey planner link at 08:30 from the area's centre to the hub (or the place without one)."""
    hub = entry.get("hub") or {}
    target = (place or {}).get("target") or {}
    destination = (hub["location"][1], hub["location"][0]) if hub.get("location") else \
        (target["latitude"], target["longitude"]) if target.get("kind") == "point" else None
    origin = (center[1], center[0]) if center else None
    matrix = entry.get("reach")
    for mode, item in (entry.get("modes") or {}).items():
        if not isinstance(item, dict) or "fact" in item:
            continue
        minutes = item.get("minutes")
        quality = item.get("quality") if item.get("quality") in facts.QUALITIES else "unknown" if minutes is None \
            else "estimate" if entry.get("estimate") or item.get("estimate") else "modelled"
        modelled = reach.fact_basis(matrix["band"], matrix.get("exact", False), matrix.get("source")) if matrix else (
            f"weekday 08:00-09:00 from the area's centre via {hub.get('name') or 'the hub'} "
            "(median; range p10-p90 plus the last leg)")
        basis = {"modelled": modelled, "estimate": "straight-line estimate", "unknown": "no timed journey"}.get(quality)
        # The area matrix's own check goes to the pin's area point at the band's time, never to the pin.
        verify = (entry.get("fact") or {}).get("verifyUrl") if matrix else facts.tfl_verify_url(origin, destination)
        item["fact"] = facts.minutes_fact(
            minutes, quality, basis=basis, value_range=item.get("range"), as_of=timetable,
            verify_url=verify if mode in ("transit", "rail") else None)
        if matrix and quality == "modelled" and mode == (place or {}).get("mode", "transit"):
            item["fact"]["source"] = (entry.get("fact") or {}).get("source") or item["fact"]["source"]  # the matrix's


class OpenSearchInput(StrictInput):
    link: str = Field(min_length=20, max_length=8000, description=(
        "[input value] A Close Knit link the user shared (…#profile=v1.…, v2. or v3.), e.g. from 'Discuss with Claude' on the site."))
    top_n: int = Field(default=8, ge=1, le=20, description="[paging] How many areas to return.")


def _open_shared_search(context: ToolContext, args: OpenSearchInput) -> dict:
    try:
        profile = share_links.profile_from_link(args.link)
    except ValueError as error:
        raise evidence.MalformedQuery(str(error)) from error
    dropped = profile.pop("droppedFactors", [])
    out = _shortlist(context, profile, top_n=args.top_n, include_over_budget=True, only_in_zones=False,
                     schema_version="tool-open-shared-search.v1", caveats=_find_caveats(
                         profile["market"], profile.get("propertyType"), _scores_schools(profile)))
    if dropped:
        out["caveats"].append(f"The link also asked for {', '.join(dropped)}: no longer a priority here, so it was "
                              "dropped as the site does when it opens the link.")
    marks = profile.get("marks") or {}
    out["value"]["search"] = {
        "places": [{"label": place["label"], "mustReachWithin": place["targetMinutes"] if place.get("must") else None,
                    "withinMinutes": place["targetMinutes"], "mode": place["mode"]} for place in _criteria(profile, "place")],
        "liked": marks.get("liked", []), "ruledOut": marks.get("excluded", []), "notes": marks.get("notes", {}),
        "custom": [{"label": entry["criterion"]["label"], "direction": entry["direction"], "must": bool(entry.get("must"))}
                   for entry in _criteria(profile, "custom")],
        "criteria": [{"id": item["id"], "priority": item["priority"], "must": item["must"]}
                     for item in out["value"]["criteria"]],
    }
    out["caveats"].append("This is the user's own search from the site: their notes are private context for "
                          "this conversation, not facts about the areas.")
    return out


def _price_levels(context: ToolContext, profile: Mapping[str, Any], rows: list[Mapping[str, Any]],
                  served: Any = None) -> dict:
    """£/m² per LSOA for the budget fit, whether or not price level is one of the priorities
    (the evidence loader only reads factors with a weight)."""
    if not any(row["factor_id"] == "market-level" for row in rows):
        probe = {"schemaVersion": "preference-profile.v1", "market": profile.get("market", "buy"),
                 "targetBudget": profile["targetBudget"], "maximumBudget": profile["maximumBudget"],
                 "factors": [{"factorId": "market-level", "weight": 1, "direction": "lower",
                              "minimumUtility": None, "maximumUtility": None}]}
        rows = _match_rows(context, probe, served)
    return {row["geography_id"]: row["raw_value"] for row in rows if row["factor_id"] == "market-level"}


def _find_caveats(market: str, property_type: str | None = None, schools_scored: bool = False) -> list[str]:
    caveats = ["Scores rank areas against these priorities only; at most one area per neighbourhood "
               "(MSOA) is shown so the list stays varied.",
               ("Price growth is not scored" if schools_scored else "Schools and price growth are not scored")
               + ": check it with get_area_overview before recommending an area."]
    if market == "buy":
        # A typed search prices each area on the type's figure (round 4 landlord: this line called them ballparks).
        price = ("estimatedPrice is the type's area figure (priceBasis says which), a ballpark-ppm row the area's "
                 "median £/m² × an assumed floor area for the bedroom count; neither is a valuation"
                 if property_type not in (None, "any") else
                 "estimatedPrice = the area's median £/m² × an assumed floor area for the bedroom count; a ballpark "
                 "for screening, never a valuation")
        caveats.append(f"{price}. budgetFit: within ≤ max, "
                       f"stretch ≤ {round((STRETCH - 1) * 100)}% over, over beyond that.")
    else:
        caveats += RENT_CAVEATS
    return caveats


def _one_per_neighbourhood(candidates: list, places: Mapping[str, dict], top_n: int, per_lad: int | None = None,
                           zone_boroughs: list[str] = ()) -> list:
    """At most one area per neighbourhood (MSOA) and, with no zones, `per_lad` per local authority, so one cheap
    borough cannot fill the list; with borough zones, the best area of each borough is kept first (when it
    scored). The list stays in rank order."""
    picked: list[int] = []
    seen: set = set()
    per: dict = {}

    def take(index: int) -> None:
        place = places.get(candidates[index][0]["geographyId"], {})
        seen.add(place.get("parentId") or candidates[index][0]["geographyId"])
        per[place.get("borough")] = per.get(place.get("borough"), 0) + 1
        picked.append(index)

    def free(index: int) -> bool:
        place = places.get(candidates[index][0]["geographyId"], {})
        lad = place.get("borough")
        return (place.get("parentId") or candidates[index][0]["geographyId"]) not in seen \
            and (per_lad is None or lad is None or per.get(lad, 0) < per_lad)

    for borough in zone_boroughs[:top_n]:
        index = next((i for i, (result, _) in enumerate(candidates)
                      if places.get(result["geographyId"], {}).get("borough") == borough and free(i)), None)
        if index is not None:
            take(index)
    for index in range(len(candidates)):
        if len(picked) >= top_n:
            break
        if index not in picked and free(index):
            take(index)
    return [candidates[index] for index in sorted(picked)]


def _zone_borough_names(context: ToolContext, zones: list[Mapping[str, Any]]) -> dict[str, str]:
    """Borough zone id -> its name (as area_lookup names an area's borough)."""
    ids = [zone["id"] for zone in zones if zone.get("kind") == "borough"]
    found = _places(context, ids)
    return {zone_id: found[zone_id]["name"] for zone_id in ids if zone_id in found}


def _standing_scores(pack: Mapping[str, Any]) -> dict[int, float]:
    """match_model's tie-break standing (unchanged formula) as 0-100, keyed by id() of the pack's results: the
    weighted share of scored areas each area beats, criterion by criterion, over the ranked criteria's total weight.
    It is additive, so one zero fit costs only its own weight; a coverage gap counts as missing."""
    criteria = pack["criteria"]
    total = sum(spec["weight"] for spec in criteria if not spec["must"] and spec.get("weight"))
    if not total:
        return {}
    views = decision.without_gaps(pack["values"])
    raw = match_model._standing(views, criteria)
    return {id(result): round(100 * raw[id(view)] / total, 1)
            for result, view in zip(pack["values"], views) if id(view) in raw}


def _unscored_places(pack: Mapping[str, Any]) -> set[str]:
    """Place criteria with no row in any area: the nearest-place search timed out (or found nothing)."""
    places = {spec["id"] for spec in pack["criteria"] if spec["kind"] == "place"}
    seen = {component["factorId"] for result in pack["values"] for component in result["components"]}
    return places - seen


def _timeout_caveats(profile: Mapping[str, Any], timed_out: set[str]) -> list[str]:
    labels = {f"place:{item['id']}": item["label"] for item in _criteria(profile, "place")}
    return [f"Place '{labels.get(criterion, criterion)}' could not be scored: the nearest-place search timed out or "
            "found no match, so it is in notScored (cause timeout); retry, or pin a particular place."
            for criterion in sorted(timed_out)]


def _zeroed_by(areas: list[Mapping[str, Any]], criteria: list[Mapping[str, Any]]) -> dict | None:
    """When every listed area scores 0: the ranked criterion that zeroes most of them."""
    if not areas or any(area["score"] for area in areas):
        return None
    counts: dict[str, int] = {}
    ballpark = 0
    for area in areas:
        for factor in area["factors"]:
            # The score reads modelFit where a typed search refit the budget on the same-type figure (round 4).
            if not factor.get("must") and (factor.get("modelFit", factor.get("fit")) or 0) <= 0:
                counts[factor["factorId"]] = counts.get(factor["factorId"], 0) + 1
                ballpark += factor["factorId"] == "affordability" and (factor.get("fit") or 0) > 0
    if not counts:
        return None
    criterion = max(counts, key=lambda key: (counts[key], key))
    if criterion == "affordability" and ballpark:
        return {"criterionId": criterion, "name": "budget", "areas": counts[criterion], "ballpark": True}
    spec = next((item for item in criteria if item["id"] == criterion), {"kind": "", "id": criterion})
    return {"criterionId": criterion, "name": _criterion_name(spec), "areas": counts[criterion]}


def _zeroed_caveats(zeroed: Mapping[str, Any] | None) -> list[str]:
    if not zeroed:
        return []
    if zeroed.get("ballpark"):
        return [f"Every listed area scores 0: score is the map's, which reads the budget on the £/m² ballpark for "
                f"the bedrooms (modelRawValue, modelFit) and finds no fit in {zeroed['areas']} of them; budgetBand "
                "(which leads the order) and the budget factor's fit read the same-type figure, so quote budgetLabel, "
                "not score."]
    return [f"Every listed area scores 0: '{zeroed['name']}' has no fit in {zeroed['areas']} of them, so the list "
            "is ordered by standing; widen that criterion (a soft edge) or make it must to filter."]


def _type_price_caveats(property_type: str | None, type_levels: Mapping[str, float]) -> list[str]:
    if not property_type:
        return []
    kind = "houses (detached, semi-detached and terraced)" if property_type == "house" else "flats"
    figure = (f"estimatedPrice, budgetFit and the budget filter read one figure for {kind}, typicalPrice "
              f"(priceBasis says which): typical-12m = the median price of the last 12 months' sales (the LSOA, "
              f"else its MSOA, at least {repository.TYPICAL_MIN_SALES}); msoa-type-median-36m = the MSOA's 36-month "
              "median; ballpark-ppm = the £/m² ballpark for the bedrooms. A house figure below the area's flat "
              "figure steps up a level. get_area_overview and assess_listing quote the same figure for the type.")
    if not type_levels:
        return [figure, f"No same-type £/m² for {kind} is loaded, so a ballpark uses all home types."]
    return [figure]


def _add_nearest_top_schools(context: ToolContext, profile: Mapping[str, Any], areas: list[dict]) -> None:
    """nearestTopSchool on each area for a top_school place: the nearest of its region's top N (name, urn, rank,
    selective, gender, faith)."""
    rule = next((item for item in _criteria(profile, "place") if item["target"]["kind"] == "school"), None)
    if rule is None or not areas:
        return
    target = rule["target"]
    found = _with_connection(context, lambda connection: repository.nearest_top_schools(
        connection, [area["geographyId"] for area in areas], target["phase"], target["top"],
        target.get("rankBy") or "results", target.get("selective"), target.get("gender"))) or {}
    for area in areas:
        school = found.get(area["geographyId"])
        minutes = next((factor["rawValue"] for factor in area["factors"] if factor["factorId"] == f"place:{rule['id']}"),
                       None)
        area["nearestTopSchool"] = {**school, "minutes": minutes} if school else None


def _criterion_name(criterion: Mapping[str, Any]) -> str:
    """A ranked criterion in a word or two: the layer of a range ("crime"), else its kind or id."""
    if criterion["kind"] == "range":
        return str(criterion.get("layer") or criterion["id"])
    return {"budget": "budget", "custom": "custom criterion"}.get(criterion["kind"], str(criterion["id"]))


# Greater Manchester Police publishes no street-level crime to police.uk, so crime is missing in its ten boroughs.
GMP_BOROUGHS = frozenset({"Bolton", "Bury", "Manchester", "Oldham", "Rochdale", "Salford", "Stockport", "Tameside",
                          "Trafford", "Wigan"})
GMP_CAUSE = "Greater Manchester Police publishes no street-level crime to police.uk"


def _no_data_cause(name: str, borough: str | None) -> str | None:
    """Why a criterion has no data in an area, when we know: crime in a Greater Manchester borough."""
    return GMP_CAUSE if name.startswith("crime") and borough in GMP_BOROUGHS else None


def not_scored(result: Mapping[str, Any], criteria: list[Mapping[str, Any]], borough: str | None = None,
               timed_out: set[str] = frozenset()) -> list[dict]:
    """The ranked criteria an area has no data for (no crime is published for Greater Manchester; a place whose
    nearest-place search timed out): each counts as half a fit (match_model.MISSING_FIT), so the area's row says
    so, and why when known."""
    scored = {component["factorId"] for component in result["components"]}
    out = []
    for item in criteria:
        if item["must"] or item["id"] in scored:
            continue
        name = _criterion_name(item)
        cause = "timeout" if item["id"] in timed_out else _no_data_cause(name, borough)
        entry = {"criterionId": item["id"], "name": name, "reason": "no-data",
                 "text": f"not scored: {name} ({cause or 'no data'})"}
        if cause:
            entry["cause"] = cause
        out.append(entry)
    return out


def _not_scored_caveats(areas: list[Mapping[str, Any]]) -> list[str]:
    missing: dict[str, list[str]] = {}
    causes: dict[str, str] = {}
    for area in areas:
        for item in area["notScored"]:
            missing.setdefault(item["name"], []).append(area.get("title") or area["name"] or area["geographyId"])
            if item.get("cause"):
                causes[item["name"]] = item["cause"]
    return [f"Not scored: {name} ({causes.get(name, 'no data')}) for {len(names)} of {len(areas)} areas "
            f"({', '.join(names[:3])}{', …' if len(names) > 3 else ''}); it counts as half a fit there, so say so."
            for name, names in missing.items()]


# Factor fields shown only when a component carries them (WS1: estimates and unverified musts).
OPTIONAL_FACTOR_KEYS = ("percentile", "verified", "basis", "nationalRailEstimate", "nationalRailNotModelled")


def _area_entry(rank: int, result: Mapping[str, Any], estimate: dict, places: Mapping[str, dict],
                profile: Mapping[str, Any], criteria: list[Mapping[str, Any]] = (), *, standing: float | None = None,
                timed_out: set[str] = frozenset(), typical: Mapping[str, Any] | None = None,
                budget_must: bool = False) -> dict:
    area_id = result["geographyId"]
    place = places.get(area_id, {})
    specs = {spec["id"]: spec for spec in criteria}
    items = {f"place:{item['id']}": item for item in _criteria(profile, "place")}
    factors = []
    for component in result["components"]:
        factor = {key: component.get(key) for key in ("factorId", "rawValue", "unit", "fit", "fitKind", "must",
                                                       "priority", "scale")}
        factor.update({key: component[key] for key in OPTIONAL_FACTOR_KEYS if key in component})
        if decision.is_place(component):
            # verified: true means met (decision.place_status), on any place, must or not.
            status, reasons = decision.place_status(component)
            factor["verified"] = status == "met"
            factor.update({key: True for key in ("nationalRailMixed", "coverageGap") if component.get(key)})
            if reasons:
                factor["reasons"] = reasons
            factor["fact"] = _place_fact(component, place.get("center"), items.get(component["factorId"]))
            factor["quality"] = factor["fact"]["quality"]  # measured, modelled, estimate or unknown (a gap)
            factor["label"] = _place_label(component, factor["fact"],
                                           (items.get(component["factorId"]) or {}).get("mode", "transit"))
        elif component["factorId"] == "affordability" and estimate.get("priceBasis") not in (None, "ballpark-ppm") \
                and estimate.get("estimatedPrice") is not None:
            # One price per area (round 4, 2a): the budget reads the same-type figure; the model's stays aside.
            factor.update(rawValue=estimate["estimatedPrice"], unit="£", modelRawValue=component.get("rawValue"),
                          **_typed_budget_fit(estimate["estimatedPrice"], profile, component))
        elif component["factorId"] == "range:crime" and place.get("center") \
                and getattr(facts, "crime_verify_url", None) is not None:
            # WS3's police.uk link at the area's public point, latest month (round 4, 2g).
            factor["verifyUrl"] = facts.crime_verify_url(place["center"][1], place["center"][0], None)
        if component["must"]:
            factor["mustStatus"] = _component_must_status(component)
        counted = _counted_point(specs.get(component["factorId"]), place.get("center"), profile)
        if counted is not None:
            factor["countedPoint"] = counted
        factors.append(factor)
    band = estimate.get("budgetBand") or decision.budget_band(estimate, typed="homeType" in estimate)
    tier, tier_reasons = decision.area_tier(result, budget_unknown=budget_must and band == "unknown")
    return {
        "rank": rank, "geographyId": area_id, "name": result["name"], "title": place.get("title"), "borough": place.get("borough"),
        "center": place.get("center"), "outcodes": place.get("outcodes", [])[:3],
        "score": result["score"], "mapScore": result["score"], "standing": standing,
        "tier": tier or "met", "tierReasons": tier_reasons, "meets": _meets(result, criteria),
        "aheadBecause": _ahead_because(result, criteria), "percentile": result.get("percentile"),
        "evidenceCompleteness": result["evidenceCompleteness"], "inZone": result.get("inZone"),
        "why": result.get("reasons", []), "weakest": result.get("weakest", []),
        "factors": factors,
        **({"trips": trips} if (trips := _trip_summary(result["components"], _timed(items))) else {}),
        "unverifiedMust": tier == "unverified",
        **({"mustStatus": decision.MUST_STATUS[tier]} if tier else {}),
        "notScored": not_scored(result, list(criteria), place.get("borough"), timed_out),
        # budgetFit reads as the band: a typed search's ballpark or implausible figure is never "within" (row 6).
        **estimate, "budgetBand": band, "budgetFit": band,
        "budgetLabel": decision.budget_label(estimate, band, profile["maximumBudget"], profile["market"],
                                             estimate.get("homeType"), typical),
        "priceFact": _rent_noted(facts.price_fact(estimate, profile["market"], typical), estimate),
        **({"typicalPrice": _typical_entry(typical)} if profile.get("market") == "buy" else {}),
        "links": share_links.area_links(area_id, profile),
    }


# Several places (docs/reach-map.md section 12): which trip is the tight one, and the fairest areas. The map's reach
# panel applies the same reach.combine_pins rules to its pins.
FAIREST_LISTED = 5


def _timed(items: Mapping[str, Mapping[str, Any]]) -> list[tuple[str, Mapping[str, Any]]]:
    """(factorId, place) for each place with a trip limit, with the reach map on and two or more of them."""
    timed = [(factor_id, item) for factor_id, item in items.items() if item.get("targetMinutes") is not None]
    return timed if len(timed) >= 2 and feature_flags.reach_map() else []


def _trip_minutes(components: list[Mapping[str, Any]], timed: list[tuple[str, Mapping[str, Any]]]) -> list:
    raw = {component["factorId"]: component.get("rawValue") for component in components if decision.is_place(component)}
    return [raw.get(factor_id) for factor_id, _ in timed]


def _trip_summary(components: list[Mapping[str, Any]], timed: list[tuple[str, Mapping[str, Any]]]) -> dict | None:
    """meetsAll, the longest trip and the binding one (the fewest minutes to spare) of an area, or None."""
    if not timed:
        return None
    minutes = _trip_minutes(components, timed)
    [entry] = reach.combine_pins([[value] for value in minutes], [item["targetMinutes"] for _, item in timed])
    binding = timed[entry["binding"]][1]
    return {"meetsAll": entry["meetsAll"],
            "longest": {"placeId": timed[entry["longestPin"]][1]["id"], "minutes": entry["longest"]},
            "binding": {"placeId": binding["id"], "minutes": minutes[entry["binding"]],
                        "maxMinutes": binding["targetMinutes"], "spareMinutes": entry["spare"]}}


def _fairest(results: list[Mapping[str, Any]], timed: list[tuple[str, Mapping[str, Any]]]) -> list[dict] | None:
    """The areas that meet every trip limit with the longest trip closest to the best (reach.fairest), best first."""
    if not timed:
        return None
    minutes = [_trip_minutes(result["components"], timed) for result in results]
    combined = reach.combine_pins([list(column) for column in zip(*minutes)] if minutes else [[] for _ in timed],
                                  [item["targetMinutes"] for _, item in timed])
    return [{"geographyId": results[index]["geographyId"], "name": results[index]["name"],
             "longestMinutes": combined[index]["longest"],
             "longestPlace": timed[combined[index]["longestPin"]][1]["id"],
             "bindingPlace": timed[combined[index]["binding"]][1]["id"]}
            for index in reach.fairest(combined)[:FAIREST_LISTED]]


# The least fit of a same-type figure within budget: the soft edge ends at the maximum, which is still within.
TYPED_EDGE_FIT = 0.001


def _typed_budget_fit(price: float, profile: Mapping[str, Any], component: Mapping[str, Any]) -> dict:
    """The budget factor's fit on the same-type figure, by the model's own budget rule (fit 1 at or under the
    target, a soft edge to the maximum; a must ends at the maximum); the model's ballpark fit stays aside as
    modelFit (round 4 landlord: "out" on a ballpark beside a typical price within budget). A figure at the maximum
    is within budget, so it stays on the edge (TYPED_EDGE_FIT), never out."""
    maximum = profile["maximumBudget"]
    target = maximum if component.get("must") else (profile.get("targetBudget") or maximum)
    fit = match_model.range_fit(price, None, target, None, None if component.get("must") else maximum)
    if price <= maximum:
        fit = max(fit, TYPED_EDGE_FIT)
    model_fit = component.get("fit")
    return {"fit": round(fit, 3), "fitKind": match_model.fit_kind(fit), "modelFit": model_fit,
            "modelFitKind": None if model_fit is None else match_model.fit_kind(model_fit)}


def _rent_noted(price: dict | None, estimate: Mapping[str, Any]) -> dict | None:
    """A rent fact says when its ONS month is old (area_rents.stale_caveat): a newer edition may be out."""
    from . import area_rents

    note = area_rents.stale_caveat((estimate.get("estimatedRent") or {}).get("period")) if price else None
    return {**price, "note": note} if note else price


def _rent_stale_caveats(areas: list[Mapping[str, Any]]) -> list[str]:
    notes = {(area.get("priceFact") or {}).get("note") for area in areas} - {None}
    return sorted(notes)


def _link_prices(context: ToolContext, areas: list[dict], property_type: str | None) -> None:
    """Round 4 3b: each sale-price fact links HM Land Registry's sales on its figure's busiest postcode (the
    typical figure's LSOA or MSOA, the area for a ballpark), one query for the list; no postcode, no link."""
    wanted = {area["geographyId"]: (area.get("typicalPrice") or {}).get("geographyId") or area["geographyId"]
              for area in areas if (area.get("priceFact") or {}).get("unit") == "GBP"}
    if not wanted:
        return
    found = _with_connection(context, lambda connection: facts.price_postcodes(
        connection, sorted(set(wanted.values())), property_type)) or {}
    for area in areas:
        if area["geographyId"] in wanted:
            facts.link_price(area["priceFact"], found.get(wanted[area["geographyId"]]))


def _linked_crime(crime: Mapping[str, Any] | None, center: list | None, area_id: str = "") -> dict | None:
    """Round 4 3c: the overview's crime block with police.uk's street crimes around the area's public point in the
    figure's month, and how that differs from our rate; level names the geography the rate is for (an MSOA's
    rate is not its LSOAs', round 4 article)."""
    if not crime:
        return crime
    level = _area_level(area_id)
    if level == "lsoa" and crime.get("quality") == "fallback":
        level = "msoa"  # a snap-gap LSOA reads its MSOA's rate (deploy/tools/etl_crime_release.py carrier)
    if not center:
        return {**crime, "level": level}
    return {**crime, "level": level, "verifyUrl": facts.crime_verify_url(center[1], center[0], crime.get("period")),
            "verifyNote": facts.CRIME_VERIFY_NOTE.replace("the LSOA", f"the {LEVEL_WORDS.get(level, level)}")}


LEVEL_WORDS = {"lsoa": "LSOA", "msoa": "MSOA", "lad": "borough"}


def _area_level(area_id: str) -> str:
    """lsoa, msoa or lad from an area id (uk:<level>:<code>)."""
    return area_id.split(":")[1] if area_id.count(":") == 2 else "lsoa"


def _typical_entry(typical: Mapping[str, Any] | None) -> dict | None:
    return {key: typical[key] for key in ("value", "n", "windowMonths", "geographyId", "propertyType", "priceBasis",
                                          "plausibility") if key in typical} if typical else None


def _estimated(component: Mapping[str, Any]) -> bool:
    """A place's minutes not met for sure (decision.place_status: an estimate, a gap, or modelled minutes inside
    the margin): never counted as a fully met criterion nor as a reason to rank (B1)."""
    return decision.is_place(component) and decision.place_status(component)[0] != "met"


PLACE_BASIS = {"measured": "TfL Journey Planner, weekday 08:30",
               "modelled": "weekday 08:00-09:00 from the area's centre on TfL timetables (median)",
               "estimate": "straight-line estimate"}


def _place_fact(component: Mapping[str, Any], center: list | None, item: Mapping[str, Any] | None) -> dict:
    """A place factor's minutes as a fact: modelled transit minutes carry their range to the margin's top, and a
    pinned point a TfL journey planner link at 08:30 (the link only; nothing is fetched)."""
    quality = decision.fact_quality(component)
    minutes = component.get("rawValue")
    upper = decision.upper_minutes(component)
    target = (item or {}).get("target") or {}
    verify = facts.tfl_verify_url((center[1], center[0]), (target["latitude"], target["longitude"])) \
        if center and target.get("kind") == "point" and (item or {}).get("mode") == "transit" else None
    basis = (f"the nearest found is a {minutes}-minute walk: likely a gap in the place data"
             if quality == "unknown" else component.get("basis") or PLACE_BASIS[quality])
    built = facts.minutes_fact(None if quality == "unknown" else minutes, quality, basis=basis, verify_url=verify,
                               value_range=[minutes, upper] if minutes is not None and upper != minutes else None,
                               as_of=component.get("sourceVersion"))
    # The row's own commute fact (WS-B: the one get_commute gives too) wins, except over a coverage gap.
    row_fact = component.get("rowFact")
    if component.get("withinRangeLow") and quality == "modelled":
        built["withinRangeLow"] = True  # may be within the limit: the median is over it, the range's low end inside
    return built if quality == "unknown" or not isinstance(row_fact, Mapping) else \
        {**built, **{key: value for key, value in row_fact.items() if value is not None}}


# What a non-measured place label names as its source (round 4, 2g).
# Modelled minutes take commute.HEADLINE_BASIS's words, so find_areas and get_commute name one model the same way.
LABEL_BASIS = {"straight-line": "straight-line", "rail-estimate": "rail estimate"}


def _place_label(component: Mapping[str, Any], fact: Mapping[str, Any], mode: str = "transit") -> str:
    """A place's minutes in a few words: measured "18 min, TfL Journey Planner, Tue 08:30", else a range and
    "estimate", e.g. "19-30 min, estimate (route model on TfL timetables)"."""
    minutes = fact.get("value")
    if fact.get("quality") == "unknown" or minutes is None:
        return f"no minutes: {fact.get('basis') or 'not found'}"
    if fact.get("quality") == "measured":
        try:
            # live_tfl's fact names the day it asked for (departs); asOf may be the route model's release.
            when = datetime.date.fromisoformat(str(fact.get("departs") or fact.get("asOf"))[:10]).strftime("%a") \
                + " 08:30"
        except ValueError:
            when = "weekday 08:30"
        return f"{_whole(minutes)} min, TfL Journey Planner, {when}"
    # The range decision.place_status judges (a one-figure straight line reads ± CROW_FLY_SLACK_MINUTES).
    low, high = decision.minutes_range(component) if component else fact.get("range") or (minutes, minutes)
    street = mode in reach.STREET_MODES
    if fact.get("basis") == "area-matrix":
        basis = commute.HEADLINE_BASIS["area-matrix-street" if street else "area-matrix-all"
                                       if fact.get("source") == commute.ALL_TRANSPORT_SOURCE else "area-matrix"]
    elif fact.get("quality") == "modelled":
        basis = commute.HEADLINE_BASIS["street" if street else "routed"]
    else:
        basis = LABEL_BASIS.get(component.get("basis") or fact.get("basis"), "straight-line")
    span = f"{_whole(low)}-{_whole(high)}" if _whole(low) != _whole(high) else f"about {_whole(low)}"
    return f"{span} min, estimate ({basis})"


def _whole(minutes: float) -> int:
    return int(math.floor(minutes + 0.5))


def _meets(result: Mapping[str, Any], criteria: list[Mapping[str, Any]]) -> str:
    """"4 of 5": the criteria this area fits fully (inside the band), of all the search's criteria."""
    fully = sum(1 for component in result["components"] if component["fit"] >= 1 and not _estimated(component))
    return f"{fully} of {len(criteria) or len(result['components'])}"


def _ahead_because(result: Mapping[str, Any], criteria: list[Mapping[str, Any]]) -> list[str]:
    """Up to two short reasons this area ranks where it does: its best regional percentiles on the ranked
    criteria (weighted), else the criteria it fits fully."""
    specs = {spec["id"]: spec for spec in criteria}
    scored = []
    for component in result["components"]:
        spec = specs.get(component["factorId"])
        if spec is None or component["must"] or component.get("percentile") is None \
                or spec.get("better") not in ("lower", "higher"):
            continue
        better = 100 - component["percentile"] if spec["better"] == "lower" else component["percentile"]
        scored.append((-(spec.get("weight") or 0) * better, spec["priority"], _criterion_name(spec), better))
    out = [f"{name}: better than {round(better)}% of its region's areas"
           for _, _, name, better in sorted(scored)[:2] if better >= 50]
    for component in sorted(result["components"], key=lambda item: item["priority"]):
        if len(out) >= 2:
            break
        spec = specs.get(component["factorId"], {"kind": "", "id": component["factorId"]})
        name = _criterion_name(spec)
        if component["fit"] >= 1 and not _estimated(component) and not any(line.startswith(f"{name}:") for line in out):
            out.append(f"{name}: inside the band")
    return out or [f"{_criterion_name(specs.get(factor, {'kind': '', 'id': factor}))}: best fit of the list"
                   for factor in result.get("reasons", [])[:1]]


def _counted_point(spec: Mapping[str, Any] | None, center: list | None, profile: Mapping[str, Any]) -> dict | None:
    """For a near-any-of place: the point the area counted, as the one nearest its centre in a straight line."""
    if spec is None or spec["kind"] != "place" or not center:
        return None
    item = next((place for place in _criteria(profile, "place") if f"place:{place['id']}" == spec["id"]), None)
    if item is None or item["target"]["kind"] != "any-of":
        return None
    points = item["target"]["points"]
    lon, lat = center
    index = min(range(len(points)), key=lambda i: (points[i][0] - lat) ** 2
                + ((points[i][1] - lon) * math.cos(math.radians(lat))) ** 2)
    return {"index": index, "latitude": points[index][0], "longitude": points[index][1],
            "basis": "nearest to the area's centre (straight line)"}


def _places(context: ToolContext, area_ids: list[str]) -> dict:
    if not area_ids:
        return {}
    return context.reader.area_lookup(area_ids, cancel=context.cancel)["places"]


# Similar areas read deeper than top_n when a filter (cheaper by a margin, crime, budget) thins them.
SIMILAR_POOL = 60
# With cheaper: crime may be at most this many percentile points worse than the liked area's.
SIMILAR_CRIME_SLACK = 10


def _similar_component(item: Mapping[str, Any], factor: str) -> Mapping[str, Any]:
    return next((c for c in item["components"] if c["factorId"] == factor), {})


def _similar_estimate(args: SimilarAreasInput, item: Mapping[str, Any], figure: Mapping[str, Any] | None) -> dict:
    """The similar area's price: the £/m² ballpark for the bedrooms, or with property_type the type's figure."""
    estimate = price_estimate(_similar_component(item, "market-level").get("rawValue"), args.bedrooms, "buy",
                              args.max_budget)
    return _typed_estimate(estimate, figure, args.property_type, args.max_budget) if args.property_type else estimate


def _type_figures(context: ToolContext, area_ids: list[str], property_type: str) -> dict[str, dict | None]:
    """_type_figure_for for several areas in one read: each area's figure for the type, as find_areas quotes it."""
    def read(connection: Any) -> dict:
        levels = {kind: repository.type_price_rows(connection, kind, area_ids=area_ids)
                  for kind in {property_type, "flat"}}
        market = repository.type_market(connection, area_ids)
        return {area_id: _type_figure(context)(market.get(area_id), levels.get(property_type, {}).get(area_id),
                                               property_type, levels.get("flat", {}).get(area_id))
                for area_id in area_ids}
    return (_with_connection(context, read) or {}) if area_ids else {}


def _similar_filters(args: SimilarAreasInput, item: Mapping[str, Any],
                     figure: Mapping[str, Any] | None = None) -> str | None:
    """The first filter this similar area fails, or None: cheaper by the margin, crime not worse, the budget (with
    property_type on the type's figure: a ballpark or an implausible figure is no fit)."""
    level = _similar_component(item, "market-level")
    if args.cheaper:
        target = level.get("targetRawValue")
        if level.get("rawValue") is None or (target is not None
                                             and level["rawValue"] > target * (1 - args.cheaper_by_percent / 100)):
            return "cheaper"
        crime = _similar_component(item, "crime")
        if crime.get("utility") is not None and crime.get("targetUtility") is not None \
                and crime["utility"] - crime["targetUtility"] > SIMILAR_CRIME_SLACK:
            return "crime"
    if args.max_budget and (args.bedrooms is not None or args.property_type):
        estimate = _similar_estimate(args, item, figure)
        if decision.budget_band(estimate, typed=bool(args.property_type)) != "within":
            return "max_budget"
    return None


def _find_similar_areas(context: ToolContext, args: SimilarAreasInput) -> dict:
    payload = context.reader.get_similar_areas(args.area_id, cheaper=args.cheaper, limit=SIMILAR_POOL,
                                               cancel=context.cancel)
    dropped: dict[str, int] = {}
    values = []
    figures = _type_figures(context, [item["geographyId"] for item in payload["values"]], args.property_type) \
        if args.property_type else {}
    for item in payload["values"]:
        failed = _similar_filters(args, item, figures.get(item["geographyId"]))
        if failed:
            dropped[failed] = dropped.get(failed, 0) + 1
            continue
        values.append(item)
    values = values[:args.top_n]
    places = _places(context, [args.area_id] + [item["geographyId"] for item in values])
    areas = []
    for index, item in enumerate(values):
        place = places.get(item["geographyId"], {})
        figure = figures.get(item["geographyId"])
        areas.append({
            "rank": index + 1, "geographyId": item["geographyId"], "name": item["name"], "title": place.get("title"),
            "borough": place.get("borough"), "center": place.get("center"),
            "outcodes": place.get("outcodes", [])[:3], "similarity": item["similarity"],
            "factors": [{key: c[key] for key in ("factorId", "rawValue", "unit", "utility")}
                        for c in item["components"]],
            **_similar_estimate(args, item, figure),
            **({"typicalPrice": _typical_entry(figure)} if args.property_type else {}),
            "links": share_links.area_links(item["geographyId"]),
        })
    origin = places.get(args.area_id, {})
    caveats = ["Similarity compares crime, deprivation, income, price level and station access "
               "percentiles; never who lives there.",
               f"estimatedPrice is the typical {args.property_type} price, all sizes (priceBasis says which; "
               "get_area_overview(property_type) quotes the same figure), else the £/m² ballpark."
               if args.property_type else
               "estimatedPrice (when bedrooms is given) is a ballpark from the £/m² level, not a valuation."]
    if args.cheaper:
        caveats.append(f"cheaper keeps areas whose £/m² level is at least {args.cheaper_by_percent}% below "
                       f"{payload['name']}'s and whose crime percentile is at most {SIMILAR_CRIME_SLACK} points worse.")
    # When the filters empty the list, say which one dropped how many similar areas (#242).
    emptied = None
    similar = (payload.get("candidates") or {}).get("similar", 0)
    if not areas and args.cheaper and not dropped.get("crime") and not dropped.get("max_budget"):
        emptied = {"constraint": "cheaper", "kind": "cheaper", "areasBefore": similar}
        caveats.append(f"No areas are left: none of the {similar} similar areas has a lower price level than "
                       f"{payload['name']} (or its price level is unknown); drop cheaper to see them.")
    elif not areas and dropped:
        constraint = max(dropped, key=lambda key: dropped[key])
        emptied = {"constraint": constraint, "kind": constraint, "areasBefore": sum(dropped.values())}
        caveats.append(f"No areas are left: {constraint} ruled out the {sum(dropped.values())} similar areas read; "
                       "relax it to see them.")
    value = {"like": {"geographyId": args.area_id, "name": payload["name"], "title": origin.get("title"),
                      "borough": origin.get("borough")},
             "cheaper": args.cheaper, "comparedOn": payload["factors"], "areas": areas, "emptiedBy": emptied,
             "droppedBy": dropped}
    catalogue = context.reader.list_metrics(cancel=context.cancel)
    metric_ids = [match_model.FACTOR_LAYERS[factor] for factor in payload["factors"]
                  if factor in match_model.FACTOR_LAYERS]
    return envelope.wrap(
        value, schema_version="tool-find-similar-areas.v1", release_id=payload["productReleaseId"],
        confidence="medium" if areas else "none",
        evidence=[{"kind": "similarity", "geographyId": a["geographyId"], "similarity": a["similarity"]}
                  for a in areas],
        sources=envelope.sources_for(metric_ids, catalogue),
        caveats=caveats)


def _get_area_overview(context: ToolContext, args: AreaOverviewInput) -> dict:
    from . import area_rents

    pack = context.reader.get_area_pack(args.area_id, cancel=context.cancel)
    place = _places(context, [args.area_id]).get(args.area_id, {})
    catalogue = context.reader.list_metrics(cancel=context.cancel)
    trend, trend_versions, trend_aggregated = _price_trend(context, args.area_id, catalogue)
    full_trend = trend
    if args.detail == "summary":
        trend = _quarterly(trend)
    market = pack.get("market") or {}
    resale = (market.get("resale") or {}).get("medianPricePerSquareMetre")
    # Same £/m² basis as find_areas / find_similar_areas (#209): the latest 12-month index
    # level (the last priceTrend point), not market.resale's 36-month median.
    level = full_trend[-1]["value"] if full_trend else resale
    type_rows = _type_market_rows(context, args.area_id)
    if args.property_type:
        typical = _type_figure_for(context, args.area_id, args.property_type, type_rows)
    else:
        typical = repository.typical_price(type_rows) if type_rows else None
    rent = None
    rent_bedrooms = 2 if args.bedrooms is None else args.bedrooms
    if args.market == "rent" and rent_bedrooms >= 1:  # no studio figure (ONS PIPR): no rent block
        rent = _rent_levels(context.reader.rent_levels(rent_bedrooms, [args.area_id]), [args.area_id])[0]
    located = _location(context, args.area_id)
    health = _health(context, args.area_id)
    hpi = _hpi(context, args.area_id)
    council_tax = _council_tax(context, args.area_id)
    build_age = _build_age(context, args.area_id)
    planning = _planning(context, args.area_id)
    deprivation = _deprivation(context, args.area_id)
    home = _home(context, args.area_id)
    is_lsoa = args.area_id.startswith("uk:lsoa:")
    # The region its percentiles and comparisons are within; the London-only sources (LAEI air, TfL zones) are
    # named for a London area only.
    region = (located or {}).get("rankScope") or (home or {}).get("rankScope") or {}
    region_name = region.get("name") or "London"
    in_london = region_name == "London"
    # A renter gets no purchase ballpark (m6).
    estimate = price_estimate(level, args.bedrooms, "buy") if args.bedrooms is not None and args.market == "buy" \
        else None
    value = {
        **({"rent": {**rent, "bedrooms": rent_bedrooms}} if rent else {}),
        "geographyId": args.area_id, "name": pack["name"], "title": place.get("title"),
        "borough": place.get("borough"),
        "center": place.get("center"), "outcodes": place.get("outcodes", [])[:3],
        "typicalPrice": _typical_entry(typical), "flood": _flood_line(context, args.area_id),
        "market": market, "hpi": hpi, "crime": _linked_crime(pack.get("crime"), place.get("center"), args.area_id),
        "noise": pack.get("noise"),
        "schools": pack.get("schools"), "priceTrend": trend, "location": located,
        "home": home, "councilTax": council_tax, "buildAge": build_age, "planning": planning,
        "deprivation": deprivation,
        "health": health,
        "gettingAround": _getting_around(context, args.area_id),
        "estimate": estimate,
        "links": share_links.area_links(args.area_id),
    }
    sources = release_sources(context, sorted(
        _pack_sources(pack) | set((located or {}).get("sourceVersions", []))
        | set((health or {}).get("sourceVersions", []))
        | _block_sources(hpi, council_tax, build_age, planning, home, deprivation)), catalogue)
    if value.get("gettingAround"):
        # gettingAround's stations and park are OpenStreetMap (#215).
        sources.append(_osm_place_source())
    if trend:
        # The £/m² release behind priceTrend (#215).
        sources += envelope.sources_for([PRICE_METRIC], catalogue)
    if rent and rent.get("sourceVersion"):
        sources += release_sources(context, [rent["sourceVersion"]], catalogue)
    # "high" needs the market block and an observed £/m² point: a fallback trend is the wider
    # area's series, not this neighbourhood's (#163).
    latest_quality = trend[-1].get("quality") if trend else None
    confidence = "high" if market.get("available") and latest_quality != "fallback" else "medium"
    observations = [{"kind": "metric-observation", "metricId": PRICE_METRIC, **point,
                     **({"sourceVersion": trend_versions[point["period"]]}
                        if point["period"] in trend_versions else {})}
                    for point in trend[-12:]]
    summary = args.detail == "summary"
    if summary:
        # P1-13: the summary stays under 20 KB; the observations repeat priceTrend, so only detail='full' has them.
        value, sources, observations = _compact_overview(value, args.property_type), _compact_sources(sources), []
    return envelope.wrap(
        value, schema_version="tool-area-overview.v1", release_id=pack["productReleaseId"],
        confidence=confidence,
        evidence=observations,
        sources=sources,
        caveats=["Crime is per 1,000 residents over 12 months; noise shares are of homes above 55/65 dB "
                 "Lden; schools are state schools within 1.5 km with their standing Ofsted grade"
                 + (", and schools.independent the independent schools in the same radius (no Ofsted grade; most "
                    "are ISI-inspected), outside the state counts" if (pack.get("schools") or {}).get("independent")
                    else "") + ".",
                 *_crime_caveats(pack),
                 *_selective_caveats(pack),
                 *market_depth.growth_caveats(market.get("growth"), market.get("salesCount")),
                 *_block_caveats(hpi, council_tax, home, deprivation, region_name),
                 *area_block_caveats(build_age, planning),
                 *([] if is_lsoa else [
                     "schools and gettingAround are measured from one centre point of this "
                     f"{'borough' if args.area_id.startswith('uk:lad:') else 'neighbourhood (MSOA)'}, not across "
                     "it: pick an LSOA inside it for the schools, stations and parks near a home.",
                     f"crime is the whole {LEVEL_WORDS.get(_area_level(args.area_id), 'area')}'s rate (crime.level); "
                     "find_areas rows are LSOAs, so compare an LSOA's overview with them."]),
                 # The non-aggregated line repeated the market.growth and estimate caveats (P1-13).
                 *(["priceTrend is the median £/m² of the area's neighbourhoods (LSOAs) by period, not of the "
                    "area's own sales."] if trend_aggregated else []),
                 "estimate: a ballpark (never a valuation) from the latest 12-month £/m² index (the last priceTrend "
                 "point); market.resale is "
                 "the 36-month median. typicalPrice: the median of the last 12 months' sales (the LSOA, else its "
                 "MSOA, 10+ sales), for property_type the type's figure (priceBasis), as find_areas, assess_listing "
                 "and get_home_prices quote it: an area figure, never a home's value.",
                 *_ballpark_caveats(estimate, typical),
                 *([f"Summary (detail='full' has all): the last {TREND_POINTS} quarterly priceTrend points, quality "
                    f"and carrier where they change; hpi all homes (and property_type's); {OVERVIEW_SCHOOLS_PER_PHASE} "
                    "schools per phase; compact sources."] if summary else []),
                 *([SCHOOL_DATE_CAVEAT] if summary and (pack.get("schools") or {}).get("nearest") else []),
                 *([RENT_LEVEL_CAVEAT, *filter(None, [area_rents.stale_caveat(rent.get("month"))])] if rent else []),
                 "location: land in a conservation area, the ULEZ and the Congestion Charge zone, and "
                 "planning applications (proposals, not permissions) in the last 24 months.",
                 "health: " + ("modelled NO2 and PM2.5 at the area's homes (GLA LAEI), "
                               if feature_flags.air_quality() and in_london else "")
                 + ("summer heat on its land and " if in_london else "")
                 + "registered patients per FTE GP at practices "
                 + ("within 1 km; " if is_lsoa else "inside the area; ")
                 + f"percentiles within {region_name}, never anyone's health.",
                 "gettingAround: the nearest stations "
                 + ("(TfL zone and lines) and park from the area's centre (OpenStreetMap, TfL open data)"
                    if in_london else "and park from the area's centre (OpenStreetMap)")
                 + "; walk minutes are straight-line at 80 m a minute."])


# The GOV.UK long-term flood risk service: a link only, for one address (never fetched).
FLOOD_CHECK_URL = "https://check-long-term-flood-risk.service.gov.uk/postcode"
# The flood payload's own envelope keys, kept out of the tool's value (the envelope carries them).
FLOOD_ENVELOPE_KEYS = ("schemaVersion", "productReleaseId", "sourceVersion", "attribution", "caveats")


OVERVIEW_SCHOOLS_PER_PHASE = 3
# sourceName says what sourceId codes, so the summary keeps the name only (P1-13).
COMPACT_SOURCE_KEYS = ("release", "sourceName", "licence", "sourceUrl")
# The summary's school rows drop standingInspection.note and say it once here (P1-13).
SCHOOL_DATE_CAVEAT = ("schools: a standingInspection graded over 3 years ago (inspectionDate) may be out of date, "
                      "check the newest report at its verifyUrl; a report card has no overall grade.")
# planning.renovation fields that repeat home.extend (P1-13).
RENOVATION_HOME_KEYS = ("restrictedShare", "conservationShare", "article4Share", "listed")
# Overview blocks whose sourceVersions repeat the answer's sources.
OVERVIEW_RELEASE_BLOCKS = ("location", "health", "home", "councilTax", "buildAge", "planning", "hpi", "deprivation")
# Overview blocks whose one sourceVersion repeats a source row (P1-13; _pack_sources). flood's is in no source row,
# so it keeps its own.
OVERVIEW_RELEASE_BLOCK = ("market", "crime", "noise")
# priceTrend keys said only where they change (a fallback series sits on one carrier).
TREND_RUN_KEYS = ("quality", "carrierGeographyId")


def _compact_sources(sources: list[Mapping[str, Any]]) -> list[dict]:
    """The summary's sources (P1-13): release, sourceName, licence and sourceUrl, each row once."""
    out, seen = [], set()
    for source in sources:
        row = {key: source[key] for key in COMPACT_SOURCE_KEYS if source.get(key) is not None}
        key = json.dumps(row, sort_keys=True)
        if row and key not in seen:
            seen.add(key)
            out.append(row)
    return out


# The UK HPI types (uk_hpi.TYPES) a summary keeps for a property_type, beside "all".
HPI_TYPES = {"house": ("detached", "semi", "terraced"), "detached": ("detached",), "semi-detached": ("semi",),
             "terraced": ("terraced",), "flat": ("flat",)}


def _compact_overview(value: dict, property_type: str | None = None) -> dict:
    """The summary overview (P1-13): hpi for all homes and the property_type's own, at most
    OVERVIEW_SCHOOLS_PER_PHASE schools per phase without their release or empty fields, no block release lists (the sources hold them), no empty growth or priceTrend fields, and
    priceTrend's quality and carrier only where they change, its sample count on the latest point. Round 4 (20.8 KB):
    each fact once, so no new-build fields without new-build sales, no renovation shares home.extend holds, no
    borough or region a block shares with home. links.area stays: the ChatGPT widget links the area page from it."""
    out = dict(value)
    for key in (*OVERVIEW_RELEASE_BLOCKS, *OVERVIEW_RELEASE_BLOCK):
        if isinstance(out.get(key), dict):
            out[key] = {name: item for name, item in out[key].items() if name not in ("sourceVersions", "sourceVersion")}
    market = out.get("market")
    if isinstance(market, dict):
        if isinstance(market.get("growth"), dict):
            market = {**market, "growth": {name: item for name, item in market["growth"].items() if item is not None}}
        if not (market.get("newBuild") or {}).get("sampleSize"):  # no new-build sales: nothing to say
            market = {name: item for name, item in market.items() if name not in ("newBuild", "newBuildPremiumPercent")}
        out["market"] = market
    renovation = (out.get("planning") or {}).get("renovation")
    if isinstance(renovation, dict) and (out.get("home") or {}).get("extend"):
        out["planning"] = {**out["planning"], "renovation": {
            name: item for name, item in renovation.items() if name not in RENOVATION_HOME_KEYS}}
    home = out.get("home") or {}
    for key, field in (("location", "rankScope"), ("councilTax", "borough"), ("hpi", "borough")):
        # home names the area's region and borough once; a block on the same one need not repeat it.
        if isinstance(out.get(key), dict) and home.get(field) and out[key].get(field) == home[field]:
            out[key] = {name: item for name, item in out[key].items() if name != field}
    hpi = out.get("hpi")
    if isinstance(hpi, dict) and isinstance(hpi.get("types"), list):
        keep = ("all", *HPI_TYPES.get(property_type or "", ()))
        out["hpi"] = {**hpi, "types": [row for row in hpi["types"] if row.get("type") in keep]}
    out["schools"] = _compact_schools(out.get("schools"))
    trend, last = [], {}
    for point in out.get("priceTrend") or []:
        trend.append({name: item for name, item in point.items()
                      if item is not None and not (name in TREND_RUN_KEYS and last.get(name) == item)
                      and name != "carrierSampleCount"})
        last.update({name: point.get(name) for name in TREND_RUN_KEYS})
    if trend and (out["priceTrend"][-1].get("carrierSampleCount") is not None):
        trend[-1]["carrierSampleCount"] = out["priceTrend"][-1]["carrierSampleCount"]
    out["priceTrend"] = trend
    return out


def _compact_schools(schools: Mapping[str, Any] | None) -> dict | None:
    if not schools:
        return schools

    def row(school: Mapping[str, Any]) -> dict:
        out = {name: item for name, item in school.items() if name != "sourceVersion" and item is not None}
        standing = out.get("standingInspection")
        if isinstance(standing, dict):
            # latestInspection and year repeat the grade and inspectionDate; the note is SCHOOL_DATE_CAVEAT. A newer
            # report card or a "Graded areas, no overall grade" visit is not a repeat, so it stays.
            grade, year = standing.get("grade"), standing.get("year")
            if grade and out.get("latestInspection") in (grade, f"{grade} ({year})"):
                out.pop("latestInspection")
            out["standingInspection"] = {
                name: item for name, item in standing.items() if item is not None and name != "note"
                and not (name == "year" and standing.get("inspectionDate"))}
        return out

    taken: dict = {}
    nearest = []
    for school in schools.get("nearest") or []:
        phase = school.get("phase")
        if taken.get(phase, 0) < OVERVIEW_SCHOOLS_PER_PHASE:
            taken[phase] = taken.get(phase, 0) + 1
            nearest.append(row(school))
    out = {**schools, "nearest": nearest}
    independent = schools.get("independent")
    if isinstance(independent, dict):
        out["independent"] = {**independent, "nearest": [
            row(school) for school in (independent.get("nearest") or [])[:OVERVIEW_SCHOOLS_PER_PHASE]]}
    return out


def _get_flood_risk(context: ToolContext, args: FloodRiskInput) -> dict:
    """Flood bands for the area's land and, with a UPRN, that home's bands (#163)."""
    from . import flood

    payload = flood.area_flood(context.reader, args.area_id, args.uprn, cancel=context.cancel)
    value = {key: item for key, item in payload.items() if key not in FLOOD_ENVELOPE_KEYS}
    bands = _postcode_flood(context, args.postcode) if args.postcode else None
    value = {"level": "postcode" if bands else "uprn" if value.get("dwelling") else "lsoa",
             **({"postcode": bands} if bands else {}), **value}
    value["checkUrl"] = FLOOD_CHECK_URL
    sources = release_sources(context, [payload["sourceVersion"]]) if payload.get("sourceVersion") else []
    for source in sources:
        source.update(sourceId=flood.SOURCE_ID, sourceName=flood.SOURCE_NAME)
        if source.get("attribution") is None and payload.get("attribution"):
            source["attribution"] = payload["attribution"]
    return envelope.wrap(
        value, schema_version="tool-flood-risk.v1", release_id=payload["productReleaseId"],
        confidence="high" if payload["available"] else "low",
        sources=sources,
        caveats=payload.get("caveats", []) + [
            f"highestBand is the highest band covering at least {flood.HIGHEST_BAND_MIN_SHARE:.0%} of the land "
            "(highestBandRule); highestMappedBand is the highest band mapped anywhere in it, and atRiskShare the "
            "share of land in low, medium or high. Every share is of the area's land (shareOf), not of its homes. "
            "For one address, send the user to checkUrl (GOV.UK)."])


def _flood_line(context: ToolContext, area_id: str) -> dict | None:
    """The area's flood bands in one line for the overview and the listing check; None before the layer loads."""
    from . import flood

    if getattr(context.reader, "_connect", None) is None:
        return None
    try:
        payload = flood.area_flood(context.reader, area_id, cancel=context.cancel)
    except evidence.Cancelled:
        raise
    except Exception:  # noqa: BLE001 - an optional layer never breaks the answer
        answer_cache.spoil()
        return None
    if not payload.get("available"):
        return None
    out = {key: {name: (payload[key] or {}).get(name) for name in ("highestBand", "highestMappedBand", "atRiskShare")}
           if payload.get(key) else None for key in ("riversSea", "surfaceWater")}
    parts = [f"{label} {block['highestBand']} (mapped up to {block['highestMappedBand']})"
             for label, block in (("rivers and sea", out["riversSea"]), ("surface water", out["surfaceWater"])) if block]
    return {**out, "line": "Flood: " + "; ".join(parts) + " (share of land, not one home)", "checkUrl": FLOOD_CHECK_URL,
            "sourceVersion": payload.get("sourceVersion")}


FLOOD_HOME_SOURCES = (("surfaceWater", "surface water"), ("riversSea", "rivers and sea"))
FLOOD_BANDS_HIGH_FIRST = ("high", "medium", "low", "very-low")


def _postcode_flood(context: ToolContext, postcode: str) -> dict | None:
    """flood.postcode_bands (WS-C): the postcode's homes per band (level postcode); None before it loads, with no
    homes, or on any failure (an optional layer never breaks the answer)."""
    from . import flood

    read = getattr(flood, "postcode_bands", None)
    if read is None:
        return None
    try:
        return read(context.reader, civic.normalise_postcode(postcode), cancel=context.cancel) or None
    except evidence.Cancelled:
        raise
    except Exception:  # noqa: BLE001
        answer_cache.spoil()
        return None


def _listing_flood(context: ToolContext, postcode: str, area_line: Mapping[str, Any] | None) -> dict | None:
    """The listing's flood: its postcode's homes per band first (row 13), the area's land bands after (area); the
    area's line alone (level lsoa) when the postcode has none."""
    from . import flood

    bands = _postcode_flood(context, postcode)
    if bands:
        homes = bands.get("homes")
        parts = []
        for key, label in FLOOD_HOME_SOURCES:
            entry = bands.get(key) or {}
            counts = entry.get("counts", entry)  # flood.postcode_bands: {counts: {band: homes}, highestBand}
            band = next((name for name in FLOOD_BANDS_HIGH_FIRST if counts.get(name)), None)
            if band and homes:
                parts.append(f"{label} {band} for {counts[band]} of {homes} homes")
        line = bands.get("line") or f"Flood at {postcode}: " + "; ".join(parts or ["no home banded"])
        return {"level": "postcode", "postcode": bands, "line": line, "checkUrl": FLOOD_CHECK_URL, "area": area_line,
                "fact": facts.fact({key: bands.get(key) for key, _ in FLOOD_HOME_SOURCES}, "homes per band",
                                   "measured", level="postcode", source=flood.SOURCE_NAME,
                                   as_of=bands.get("sourceVersion"), basis="the postcode's homes in each band",
                                   verify_url=FLOOD_CHECK_URL, sample={"homes": homes} if homes else None)}
    if area_line is None:
        return None
    return {"level": "lsoa", **area_line,
            "fact": facts.fact({key: (area_line.get(key) or {}).get("highestBand") for key, _ in FLOOD_HOME_SOURCES},
                               "highest band on 1% of land", "measured", level="lsoa", source=flood.SOURCE_NAME,
                               as_of=area_line.get("sourceVersion"), basis="share of the area's land, not one home",
                               verify_url=FLOOD_CHECK_URL)}


RENT_LEVEL_CAVEAT = ("averageMonthlyRent is the borough's average private rent for the bedroom count (ONS Price Index "
                     "of Private Rents, new and existing tenancies): an LSOA or MSOA gets its borough's (carrier lad), so "
                     "every neighbourhood of a borough reads the same; empty for a studio or before the rents are "
                     "loaded. medianMonthlyRent is a deprecated alias holding the same value.")


def _rent_levels(rows: Mapping[str, Mapping[str, Any]], area_ids: list[str]) -> list[dict]:
    levels = []
    for area_id in area_ids:
        row = rows.get(area_id) or {}
        levels.append({"geographyId": area_id,
                       "averageMonthlyRent": None if row.get("raw_value") is None else int(row["raw_value"]),
                       "carrier": "lad", "carrierGeographyId": row.get("carrier_geography_id"),
                       "borough": row.get("borough_name"),
                       "month": str(row["period"])[:7] if row.get("period") else None,
                       "sourceVersion": row.get("source_release_id")})
    return levels


def _get_rent_levels(context: ToolContext, args: RentLevelsInput) -> dict:
    """The borough's average monthly rent by bedroom count, the figure the site shows (#163)."""
    from . import area_rents

    levels = _rent_levels(context.reader.rent_levels(args.bedrooms, args.area_ids), args.area_ids)
    releases = sorted({level["sourceVersion"] for level in levels if level["sourceVersion"]})
    known = [level for level in levels if level["averageMonthlyRent"] is not None]
    # A borough's figure standing for a neighbourhood is a fallback: medium, high only for a borough's own id.
    borough_only = all(level["geographyId"].startswith(kinds.ID_PREFIX) for level in known)
    try:
        sources = release_sources(context, releases)
    except evidence.ReleaseUnavailable:  # the rows name their release even before a catalogue is readable
        sources = [{"release": release} for release in releases]
    return envelope.wrap(
        levels, schema_version="tool-rent-levels.v1", release_id=releases[0] if releases else "",
        confidence="none" if not known else "high" if borough_only else "medium",
        sources=sources,
        # Round 3 m2: August's rents read at the end of October; an old month says a newer edition may be out.
        caveats=[RENT_LEVEL_CAVEAT, *filter(None, [area_rents.stale_caveat(
            min((level["month"] for level in known if level.get("month")), default=None))])])


def _location(context: ToolContext, area_id: str) -> dict | None:
    """The area's location block (conservation, charging zones, planning activity), None before it is loaded."""
    from . import location

    connect = getattr(context.reader, "_connect", None)
    if connect is None:
        return None
    with connect() as connection:
        return location.location_rows(connection, [area_id]).get(area_id)


def _health(context: ToolContext, area_id: str) -> dict | None:
    """The area's health block (air, summer heat, GP access), None before it is loaded."""
    from . import health

    connect = getattr(context.reader, "_connect", None)
    if connect is None:
        return None
    try:
        with connect() as connection:
            return health.health_rows(connection, [area_id]).get(area_id)
    except Exception:  # noqa: BLE001 - an optional layer never breaks the overview
        answer_cache.spoil()
        return None


def _with_connection(context: ToolContext, read):
    """`read(connection)` on the reader's connection; None before the connection or the layer exists."""
    connect = getattr(context.reader, "_connect", None)
    if connect is None:
        return None
    try:
        with connect() as connection:
            return read(connection)
    except evidence.Cancelled:
        raise
    except Exception:  # noqa: BLE001 - an optional layer never breaks the answer
        answer_cache.spoil()
        return None


def _hpi(context: ToolContext, area_id: str) -> dict | None:
    """The borough's official UK HPI (#232): average price by type and its change over 1, 5 and 10 years
    next to London's. None before migration 080 is loaded; the series line is left to the REST route."""
    from . import uk_hpi

    if getattr(context.reader, "_connect", None) is None:
        return None
    try:
        payload = uk_hpi.area_hpi(context.reader, area_id, cancel=context.cancel)
    except evidence.Cancelled:
        raise
    except Exception:  # noqa: BLE001 - an optional layer never breaks the answer
        answer_cache.spoil()
        return None
    value = payload.get("value") or {}
    if not value.get("available"):
        return None
    return {"borough": value["borough"], "latest": value["latest"],
            "types": [{key: kind[key] for key in ("type", "latestPrice", "change", "regionChange")}
                      for kind in value["types"]],
            "regionPercentile": value["regionPercentile"],
            "sourceVersions": [source["release"] for source in payload.get("sources", []) if source.get("release")]}


def _council_tax(context: ToolContext, area_id: str) -> dict | None:
    """The area's council tax bands and a typical bill (#233): aggregates over homes, never one home's band
    (that stays behind CLOSE_KNIT_COUNCIL_TAX_BAND). None before migration 082 is loaded."""
    from . import council_tax

    value = _with_connection(context, lambda connection: council_tax.council_tax_value(connection, area_id))
    if not value:
        return None
    bill = value.get("typicalBill") or {}
    band_d = bill.get("bandD")
    return {"financialYear": bill.get("financialYear"), "borough": value["borough"], "boroughBandD": band_d,
            "typicalBand": value["medianBand"], "typicalYearlyBill": bill.get("amount"),
            "mostCommonBand": value["mostCommon"], "meanBand": value["meanBand"],
            "regionPercentile": value["regionPercentile"], "homes": value["homes"],
            "bandShares": {row["band"]: row["share"] for row in value["bands"]},
            "yearlyBillByBand": ({band: council_tax.bill(band, float(band_d)) for band in council_tax.BANDS}
                                 if band_d is not None else None),
            "valuationList": value["period"], "sourceVersions": value["sourceVersions"]}


def _build_age(context: ToolContext, area_id: str) -> dict | None:
    """When the area's homes were built (migration 139): the card line, the era most were built in and each era's
    share. None before it is loaded."""
    from . import build_age

    value = _with_connection(context, lambda connection: build_age.build_age_value(connection, area_id))
    if not value:
        return None
    return {"line": value["line"], "dominant": value["dominant"],
            "eraShares": {era["id"]: era["share"] for era in value["eras"]}, "datedHomes": value["datedHomes"],
            "valuationList": value["period"], "sourceVersions": value["sourceVersions"]}


def _figure(figure: Mapping[str, Any] | None) -> dict | None:
    return {key: figure[key] for key in ("value", "decided", "carrierId", "quality", "compare", "line")} \
        if figure else None


def _planning(context: ToolContext, area_id: str) -> dict | None:
    """Householder planning (migrations 140, 143): home works a year per 1,000 homes, the share refused, the
    approval rate by kind of works (London) and the Renovation score with its parts. None before it is loaded."""
    from . import planning_trends

    value = _with_connection(context, lambda connection: planning_trends.planning_trends_value(connection, area_id))
    if not value:
        return None
    kinds = value.get("kinds")
    return {"window": value["window"], "source": value["source"], "homeWorks": _figure(value["homeWorks"]),
            "refusals": _figure(value["refusals"]),
            "approvalByKind": None if kinds is None else [
                {key: item[key] for key in ("kind", "label", "approval", "decided", "carrierId", "quality", "compare", "line")}
                for item in kinds],
            "renovation": value.get("renovation"), "sourceVersions": value["sourceVersions"]}


def area_extra_blocks(context: ToolContext, area_id: str) -> dict:
    """The blocks the evidence pack adds to the REST pack: buildAge and planning (None before each is loaded)."""
    return {"buildAge": _build_age(context, area_id), "planning": _planning(context, area_id)}


def area_block_caveats(build_age: Mapping[str, Any] | None, planning: Mapping[str, Any] | None) -> list[str]:
    """What buildAge and planning are, one line each when present."""
    caveats = []
    if build_age:
        caveats.append("buildAge: homes on the VOA valuation list by recorded build period, as shares of homes with "
                       "a known period; one class before 1900, so Georgian and Victorian are never told apart. Quote "
                       "buildAge.line for the area's era.")
    if planning:
        caveats.append("planning: householder applications (extensions, lofts, alterations) decided in "
                       f"{planning['window']['first']}–{planning['window']['last']} (MHCLG PS2; GLA Planning London "
                       "Datahub for London neighbourhoods), counted, never one application. homeWorks: a year per "
                       "1,000 homes; refusals: the share refused; quality fallback: its carrierId's figure. "
                       "approvalByKind (London only): the share granted by kind of works, from descriptions. "
                       "renovation: a 0-100 score (60% approval, 30% land outside conservation areas and householder "
                       "Article 4, 10% few listed buildings), never a forecast for one home. Quote the line fields.")
    return caveats


def _home(context: ToolContext, area_id: str) -> dict | None:
    """The area's Home block (#234): conservation and householder Article 4 shares, listed buildings by
    grade, whether the borough publishes Article 4 data, broadband, settledness. None before migration 063."""
    from . import home

    return _with_connection(context, lambda connection: home.home_value(connection, area_id))


def _listed_near(context: ToolContext, postcode: str) -> list[dict] | None:
    """Listed buildings recorded within a few metres of the postcode's homes (#234); None when unknown."""
    from . import home

    return _with_connection(context, lambda connection: home.listed_near_postcode(connection, postcode))


def _deprivation(context: ToolContext, area_id: str) -> dict | None:
    """The area's official IMD decile at its latest period (#233), through the same read as get_area_metric."""
    catalogue = context.reader.list_metrics(cancel=context.cancel)
    metric = next((m for m in catalogue["metrics"] if m["id"] == DEPRIVATION_METRIC), None)
    periods = sorted(metric.get("periods", [])) if metric else []
    if not periods:
        return None
    try:
        summary = context.reader.get_area(area_id, DEPRIVATION_METRIC, periods[-1], cancel=context.cancel)["summary"]
    except (evidence.AreaNotFound, evidence.PeriodNotFound, evidence.MetricNotFound):
        return None
    if summary.get("value") is None:
        return None
    return {"decile": summary["value"], "scale": "IMD decile: 1 = most deprived tenth of England, 10 = least",
            "period": summary["period"], "regionPercentile": summary.get("regionPercentile"),
            "quality": summary.get("quality"), "carrierGeographyId": summary.get("carrierGeographyId"),
            "sourceVersions": [summary["sourceVersion"]] if summary.get("sourceVersion") else []}


def _block_sources(*blocks: Mapping[str, Any] | None) -> set[str]:
    return {release for block in blocks if block for release in block.get("sourceVersions", [])}


def _selective_caveats(pack: Mapping[str, Any]) -> list[str]:
    """Name the selective (grammar) schools among the nearest: they admit by exam, so nearness gives no place."""
    names = [school["name"] for school in (pack.get("schools") or {}).get("nearest") or [] if school.get("selective")]
    return [f"Selective (grammar) schools: {', '.join(names)} (selective: true). They admit by entrance exam, so "
            "living nearby gives no place and their results partly reflect who they admit."] if names else []


def _crime_caveats(pack: Mapping[str, Any]) -> list[str]:
    note = (pack.get("crime") or {}).get("note")
    return [f"crime: {note}"] if note else []


def _block_caveats(hpi, council_tax, home, deprivation, region_name: str = "London") -> list[str]:
    """One line per optional block present, so an agent reads each figure for what it is."""
    caveats = ["market.growth and priceTrend are the area's own £/m² index of recorded sales"
               + ("; hpi is the borough's official UK House Price Index (HM Land Registry): average price by type "
                  f"and change over 1, 5 and 10 years next to {region_name}'s (regionChange), mix-adjusted, "
                  "borough-wide, with the latest months provisional. Quote hpi for how prices moved." if hpi else ", not the official index.")]
    if council_tax:
        caveats.append("councilTax: homes by 1991 band (VOA) and the middle home's band at the borough's Band D "
                       "for the year, parish precepts included, discounts and exemptions excluded; an area "
                       "aggregate, never one home's band.")
    if deprivation:
        caveats.append("deprivation: the official Index of Multiple Deprivation decile of the area (1 = most "
                       "deprived tenth of England, 10 = least): describes the area, never a household.")
    if home:
        caveats.append("home: shares of the area's land in a conservation area or under a householder Article 4 "
                       "direction, listed buildings by list entry (one entry can be a terrace), whether the borough "
                       "publishes Article 4 data, gigabit broadband availability; the borough's planning team is "
                       "the authority.")
    return caveats


def _getting_around(context: ToolContext, area_id: str) -> dict | None:
    """The nearest stations and park from the area's centre (the site's Getting around), None before places load."""
    from . import places

    connect = getattr(context.reader, "_connect", None)
    if connect is None:
        return None
    try:
        payload = places.area_places(connect, area_id, cancel=context.cancel)
    except evidence.AreaNotFound:
        return None
    if not payload.get("available"):
        return None

    def walk(metres: float) -> int:  # 80 m a minute, as the site's 800 m = 10-minute walk
        return max(1, round(metres / 80))

    # m6/m7: the nearest park, common or nature reserve of 2 ha or more (places.nearestPark), not a shrubbery.
    park = payload["nearestPark"] if "nearestPark" in payload else (payload.get("parks") or [None])[0]
    return {
        "connectivityScore": (payload.get("connectivity") or {}).get("score"),
        "stations": [{"name": s["name"], "modes": s["modes"], "zone": s["zone"], "lines": s["lines"],
                      "walkMinutes": walk(s["distanceMetres"])} for s in payload["stations"][:3]],
        "nearestPark": {"name": park["name"], "sizeClass": park["sizeClass"],
                        "walkMinutes": walk(park["distanceMetres"])} if park else None,
    }


def _pack_sources(pack: Mapping[str, Any]) -> set[str]:
    found = set()
    for block in ("market", "crime", "noise"):
        version = (pack.get(block) or {}).get("sourceVersion")
        if version:
            found.add(version)
    for school in (pack.get("schools") or {}).get("nearest", []):
        if school.get("sourceVersion"):
            found.add(school["sourceVersion"])
    return found


TREND_POINTS = 24


def _quarterly(trend: list[dict]) -> list[dict]:
    """Every third point back from the latest, the last TREND_POINTS of them (the overview's default)."""
    return trend[::-1][::3][:TREND_POINTS][::-1]


def _ballpark_caveats(estimate: Mapping[str, Any] | None, typical: Mapping[str, Any] | None) -> list[str]:
    """Name the gap when the ballpark (£/m² × an assumed floor area, it drives budgetFit) and the typical sale
    price differ by more than 15%."""
    ballpark = (estimate or {}).get("estimatedPrice")
    if not ballpark or not typical or abs(ballpark - typical["value"]) / typical["value"] <= 0.15:
        return []
    return [f"The ballpark (£{ballpark:,.0f}, £/m² × {estimate['assumedFloorArea']} m²) differs from typicalPrice "
            f"(£{typical['value']:,}, the median recorded sale) by more than 15%: quote typicalPrice as typical; "
            "the ballpark only sets budgetFit."]


def _price_trend(context: ToolContext, area_id: str,
                 catalogue: Mapping[str, Any] | None = None) -> tuple[list[dict], dict, bool]:
    """The £/m² series for the overview, the source release behind each period (#215), and
    whether the series is the on-the-fly median of the area's LSOAs (a district/borough until
    the release stores their own series, #208)."""
    catalogue = catalogue if catalogue is not None else context.reader.list_metrics(cancel=context.cancel)
    metric = next((m for m in catalogue["metrics"] if m["id"] == PRICE_METRIC), None)
    periods = sorted(metric.get("periods", [])) if metric else []
    if not periods:
        return [], {}, False
    try:
        payload = context.reader.get_area(area_id, PRICE_METRIC, periods[-1], cancel=context.cancel)
    except (evidence.AreaNotFound, evidence.PeriodNotFound, evidence.MetricNotFound):
        return [], {}, False
    rows = [row for row in payload["metricTimeline"] if row.get("value") is not None][-120:]
    versions = {row["period"]: row["sourceVersion"] for row in rows if row.get("sourceVersion")}
    aggregated = (payload.get("summary") or {}).get("areaCount") is not None
    return ([{"period": row["period"], "value": round(row["value"]), "quality": row.get("quality"),
              "carrierGeographyId": row.get("carrierGeographyId"),
              "carrierSampleCount": row.get("carrierSampleCount")} for row in rows],
            versions, aggregated)


def _station_variants(query: str) -> list[str]:
    """A station-like query's spellings: "Liverpool St" is Liverpool Street, "Euston stn" Euston station."""
    key = search_text.normalise_query(query)
    variants = [re.sub(r"\bst$", "street", key), re.sub(r"\bstn$", "station", key),
                re.sub(r"\s+(station|stn)$", "", key)]
    return [variant for variant in dict.fromkeys(variants) if variant and variant != key]


def _search_places(context: ToolContext, args: SearchPlacesInput) -> dict:
    query = args.text()
    stations = context.reader.search_stations(query, cancel=context.cancel)
    if not stations["results"]:
        for variant in _station_variants(query):
            stations = context.reader.search_stations(variant, cancel=context.cancel)
            if stations["results"]:
                break
    found = context.reader.search_areas(query, limit=args.limit * 2, cancel=context.cancel)
    areas = [row for row in found["results"] if not row.get("addressId")][:args.limit]
    addresses = [row for row in found["results"] if row.get("addressId")][:args.limit]
    venues = _with_connection(context, lambda connection: repository.venues(connection, query, 5)) or []
    area_rows = [{**row, "kind": row.get("kind") or kinds.kind_of(row["geographyId"])} for row in areas]
    caveats = []
    if any(venue.get("facilitiesVerified") is False for venue in venues):
        # Round 2: Crystal Palace NSC's 50 m pool has been closed since 2020; OSM still maps it.
        caveats.append(f"Venues: {commute.VENUE_CAVEAT}.")
    # A full postcode the address search does not know yet: the ONS Postcode Directory (postcode_civic) still
    # places it in its neighbourhood.
    reason = None if stations["results"] or areas or addresses or venues else search_text.empty_reason(query)
    if reason == "unknown-postcode" and re.fullmatch(POSTCODE_PATTERN, query) \
            and getattr(context.reader, "postcode_area", None) is not None:
        try:
            postcode, area_id, resolved_by = postcode_area(context, query)
        except (evidence.AreaNotFound, evidence.MalformedQuery, civic.PostcodeNotFound):
            caveats.append(f"The postcode is not in the ONS Postcode Directory release we load ({civic.ONSPD_SOURCE}).")
        else:
            area_rows = [{"geographyId": area_id, "kind": kinds.kind_of(area_id), "label": postcode,
                          "friendlyName": postcode, "resolvedBy": resolved_by}]
            reason = None
    _add_lad_ids(context, area_rows)
    station_rows = stations["results"][:args.limit]
    best = _best_place(query, station_rows, area_rows, addresses, venues)
    # The typed town matched no street of that name (WS2 placeMatched false): with several streets elsewhere,
    # none is the answer (M4: "Broadview Close, Eastbourne" is never Ashford's TN25 with high confidence).
    unmatched = [row for row in area_rows if row.get("kind") == "street" and _place_unmatched(found, row)]
    candidates = [_street_candidate(row) for row in unmatched] if unmatched else None
    if len(unmatched) > 1:
        best, reason = None, "town-mismatch"
    # Round 3 m4: a best home or street not on exactly the street typed ("Chester Road E11" -> West Chester Road) is
    # no match; search_areas lists the hits as candidates.
    off_street = found.get("match") == "none" and bool(best) and (
        best["kind"] == "address" or best.get("areaKind") == "street")
    if off_street:
        candidates = candidates or found.get("candidates")
    by_kind = {"stations": station_rows, "areas": area_rows}
    # The best match's kind first, so a reader that takes the first list's first hit takes the town.
    order = ("areas", "stations") if best and best["kind"] == "area" else ("stations", "areas")
    value = {"best": best, **{key: by_kind[key] for key in order}, "venues": venues, "addresses": addresses,
             "reason": reason, **({"candidates": candidates} if candidates else {}),
             **({"match": "none"} if off_street else {"match": "street"} if found.get("match") == "street" else {})}
    if off_street and not unmatched:
        caveats.append("No recorded home or street is on exactly the street typed: best and the candidates are on "
                       "other streets. Ask the user which one they mean, or for the postcode, before using any of them.")
    if unmatched:
        caveats.append("No street of that name is recorded in the town typed: the streets listed (candidates, with "
                       "their towns and postcodes) are elsewhere. Ask the user which one they mean, or for the "
                       "postcode, before using any of them.")
    mismatch = reason == "town-mismatch"
    return envelope.wrap(
        value, schema_version="tool-search-places.v1", release_id=found["productReleaseId"],
        confidence="low" if unmatched or off_street else "none" if reason else "high",
        sources=_prefixed_sources(context, ("src-osm-", "src-os-open-names-", "src-hmlr-"))
        + ([_osm_place_source()] if venues else []),
        caveats=["Lookup only. Station ids feed find_areas.near_stations, borough ids "
                 "find_areas.boroughs, LSOA ids get_area_overview; a venue's latitude/longitude pins it as a "
                 "find_areas or get_commute place."]
        + ([f"best is the place named {best['name']} ({best['id']}); the stations only share the name: use one "
            "only if the user meant that stop."] if best and best["kind"] == "area" and station_rows else [])
        + caveats + ([search_text.reason_text(reason)] if reason and not mismatch else []))


def _place_unmatched(found: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    """Whether the street search found this street outside the town typed (placeMatched false on the payload, the
    row or its street)."""
    return False in (found.get("placeMatched"), row.get("placeMatched"), (row.get("street") or {}).get("placeMatched"))


def _street_candidate(row: Mapping[str, Any]) -> dict:
    street = row.get("street") or {}
    return {"geographyId": row["geographyId"], "name": street.get("name") or _area_name(row),
            "town": street.get("locality") or street.get("town") or street.get("borough"),
            "borough": street.get("borough"), "postcodes": list(street.get("postcodes") or [])}


def _add_lad_ids(context: ToolContext, rows: list[dict]) -> None:
    """Each LSOA or MSOA hit gains its local authority id (ladId, for find_areas.boroughs)."""
    ids = [row["geographyId"] for row in rows if row["kind"] in ("lsoa", "msoa")]
    if not ids:
        return
    try:
        found = _places(context, ids)
        msoas = {area_id: place.get("parentId") for area_id, place in found.items() if area_id.startswith("uk:lsoa:")}
        parents = _places(context, sorted({parent for parent in msoas.values() if parent})) if msoas else {}
    except evidence.Cancelled:
        raise
    except Exception:  # noqa: BLE001 - the ids are an extra: a lookup failure leaves the hits as they were
        answer_cache.spoil()
        return
    for row in rows:
        place = found.get(row["geographyId"])
        if place is None:
            continue
        parent = place.get("parentId")
        lad = (parents.get(parent) or {}).get("parentId") if row["geographyId"].startswith("uk:lsoa:") else parent
        if lad and lad.startswith(kinds.ID_PREFIX):
            row["ladId"] = lad


def _area_name(row: Mapping[str, Any]) -> str:
    return row.get("friendlyName") or str(row.get("label") or "").split(" · ")[0]


def _best_place(query: str, stations: list[dict], areas: list[dict], addresses: list[dict],
                venues: list[dict] = ()) -> dict | None:
    """The likeliest meaning of the query: a town, city or council named exactly so beats a stop that only shares
    the name ("Manchester" is the city, not Blackpool's Manchester Square tram stop). A station named exactly so (or
    a station-like spelling of it: "Liverpool St") beats a neighbourhood of that name, but not a council. A venue
    named exactly so ("London Aquatics Centre") comes next, before any partial match: a café called "Angel" never
    hides Angel station."""
    key = search_text.normalise_query(query)
    named = [row for row in areas if search_text.normalise_query(_area_name(row)) == key]
    spellings = {key, *_station_variants(query)}
    exact_station = next((row for row in stations if search_text.normalise_query(row.get("name")) in spellings), None)
    council = next((row for row in named if row["kind"] == kinds.LAD), None)
    area = council or (None if exact_station else (named[0] if named else None))
    if area:
        return {"kind": "area", "id": area["geographyId"], "name": _area_name(area), "areaKind": area["kind"]}
    venue = None if exact_station else next(
        (row for row in venues if search_text.normalise_query(row["name"]) == key), None)
    if venue:
        return {"kind": "venue", "id": venue["id"], "name": venue["name"], "venueKind": venue["kind"],
                "latitude": venue["latitude"], "longitude": venue["longitude"]}
    station = exact_station or (stations[0] if stations else None)
    if station:
        return {"kind": "station", "id": station["stationId"], "name": station.get("name")}
    if areas:
        return {"kind": "area", "id": areas[0]["geographyId"], "name": _area_name(areas[0]),
                "areaKind": areas[0]["kind"]}
    if venues:
        return {"kind": "venue", "id": venues[0]["id"], "name": venues[0]["name"], "venueKind": venues[0]["kind"],
                "latitude": venues[0]["latitude"], "longitude": venues[0]["longitude"]}
    if addresses:
        return {"kind": "address", "id": addresses[0]["addressId"], "name": addresses[0].get("label")}
    return None


def _prefixed_sources(context: ToolContext, prefixes: tuple[str, ...]) -> list[dict]:
    """Active-release source rows whose id starts with one of the prefixes (#215)."""
    table = _source_release_table(context)
    ids = [release_id for release_id in sorted(table) if release_id.startswith(prefixes)]
    if not ids:
        return []
    return market_depth.release_provenance(ids, context.reader.list_metrics(cancel=context.cancel), table)


# Each portal's home-type filter (#4): Rightmove propertyTypes, Zoopla property_sub_type, OnTheMarket prop-type.
# OpenRent has none, and the answer says so.
PORTAL_TYPE_FILTERS = {
    "rightmove": {"house": "&propertyTypes=detached,semi-detached,terraced", "flat": "&propertyTypes=flat",
                  "bungalow": "&propertyTypes=bungalow"},
    "zoopla": {"house": "&property_sub_type=detached&property_sub_type=semi_detached&property_sub_type=terraced",
               "flat": "&property_sub_type=flats", "bungalow": "&property_sub_type=bungalow"},
    "onthemarket": {"house": "&prop-type=houses", "flat": "&prop-type=flats", "bungalow": "&prop-type=bungalows"},
}
NO_TYPE_FILTER_PORTALS = ("openrent",)


def portal_links(outcode: str, market: str, max_price: int, min_bedrooms: int, property_type: str = "any") -> dict:
    """Pre-filtered searches on the portals' public pages (formats checked by hand)."""
    code = outcode.upper()
    lower = code.lower()
    beds = max(0, min_bedrooms)
    if market == "buy":
        links = {
            "rightmove": f"https://www.rightmove.co.uk/property-for-sale/{code}.html?maxPrice={max_price}&minBedrooms={beds}",
            "zoopla": f"https://www.zoopla.co.uk/for-sale/property/{lower}/?price_max={max_price}&beds_min={beds}&q={code}",
            "onthemarket": f"https://www.onthemarket.com/for-sale/property/{lower}/?max-price={max_price}&min-bedrooms={beds}",
        }
    else:
        links = {
            "rightmove": f"https://www.rightmove.co.uk/property-to-rent/{code}.html?maxPrice={max_price}&minBedrooms={beds}",
            "zoopla": (f"https://www.zoopla.co.uk/to-rent/property/{lower}/?price_frequency=per_month"
                       f"&price_max={max_price}&beds_min={beds}&q={code}"),
            "onthemarket": f"https://www.onthemarket.com/to-rent/property/{lower}/?max-price={max_price}&min-bedrooms={beds}",
            "openrent": f"https://www.openrent.co.uk/properties-to-rent/{lower}?prices_max={max_price}&bedrooms_min={beds}",
        }
    return {portal: url + PORTAL_TYPE_FILTERS.get(portal, {}).get(property_type, "") for portal, url in links.items()}


def _type_filter_caveats(property_type: str, searches: list[dict]) -> list[str]:
    if property_type == "any":
        return []
    missing = sorted({portal for search in searches for portal in search["links"] if portal in NO_TYPE_FILTER_PORTALS})
    return [f"{', '.join(missing)} has no home-type filter: its search lists every type, so check each listing is "
            f"a {property_type}."] if missing else []


def home_listing_links(postcode: str) -> dict | None:
    """One home's postcode on the portals: Rightmove's sold-prices page (past listings with their
    photos), homes for sale there on Zoopla and OnTheMarket. Links only, never fetched or hosted.
    web/src/lib/listing-links.ts builds the same (contracts/fixtures/home-listing-links.json)."""
    compact = "".join(postcode.upper().split())
    if not re.fullmatch(POSTCODE_PATTERN, compact):
        return None
    code = f"{compact[:-3]} {compact[-3:]}"
    slug = code.lower().replace(" ", "-")
    return {
        "rightmove": f"https://www.rightmove.co.uk/house-prices/{slug}.html",
        "zoopla": f"https://www.zoopla.co.uk/for-sale/property/{compact[:-3].lower()}/?q={quote(code)}",
        "onthemarket": f"https://www.onthemarket.com/for-sale/property/{slug}/",
    }


def listing_searches(places: Mapping[str, dict], area_ids: list[str], market: str, max_price: int,
                     min_bedrooms: int, per_area: int, property_type: str = "any") -> list[dict]:
    searches: dict[str, dict] = {}
    for area_id in area_ids:
        for outcode in places.get(area_id, {}).get("outcodes", [])[:per_area]:
            entry = searches.setdefault(outcode, {"outcode": outcode, "areaIds": [], "links": portal_links(
                outcode, market, max_price, min_bedrooms, property_type)})
            if area_id not in entry["areaIds"]:
                entry["areaIds"].append(area_id)
    return list(searches.values())


def _classify_area_ids(area_ids: list[str], places: Mapping[str, dict]) -> tuple[list[str], list[str], list[str]]:
    """(known ids, unknown ids, known but unsearchable non-LSOA ids): portal searches are
    built from LSOA postcode districts only, so MSOA and borough ids are named, not searched."""
    known = [area_id for area_id in area_ids if area_id in places]
    unknown = [area_id for area_id in area_ids if area_id not in places]
    unsearchable = [area_id for area_id in known if not area_id.startswith("uk:lsoa:")]
    return known, unknown, unsearchable


def _id_coverage_caveats(unknown: list[str], unsearchable: list[str]) -> list[str]:
    caveats = []
    if unknown:
        caveats.append(f"Unknown area ids skipped: {', '.join(unknown)}")
    if unsearchable:
        caveats.append("No portal search for " + ", ".join(unsearchable) + ": only LSOAs build a "
                       "postcode-district search — pass their LSOAs (from search_places) instead.")
    return caveats


def _coverage_confidence(searches: list, unknown: list[str], unsearchable: list[str]) -> str:
    if not searches:
        return "none"
    return "high" if not unknown and not unsearchable else "medium"


def _counted(search: dict, session: str | None, args: ListingLinksInput) -> dict:
    """The same search with links through /go, so a click-out from a conversation is counted;
    portalUrls keeps the direct ones for agents that read the pages."""
    area = search["areaIds"][0] if len(search["areaIds"]) == 1 else None
    links = {portal: usage.go_url(share_links.site_url(), portal, outcode=search["outcode"], market=args.market,
                                  max_price=args.max_price, min_bedrooms=args.min_bedrooms,
                                  source="mcp" if session else "api", session=session, area=area,
                                  property_type=args.property_type)
             for portal in search["links"]}
    return {**search, "links": links, "portalUrls": search["links"]}


def _get_listing_search_links(context: ToolContext, args: ListingLinksInput) -> dict:
    area_ids = list(dict.fromkeys(args.area_ids))
    places = _places(context, area_ids)
    known, unknown, unsearchable = _classify_area_ids(area_ids, places)
    searches = [_counted(search, context.session, args) for search in listing_searches(
        places, area_ids, args.market, args.max_price, args.min_bedrooms, args.outcodes_per_area, args.property_type)]
    areas = [{"geographyId": area_id, "name": places[area_id]["name"],
              "title": places[area_id].get("displayName") or places[area_id]["name"],
              "borough": places[area_id]["borough"],
              "outcodes": places[area_id]["outcodes"][:args.outcodes_per_area]}
             for area_id in known]
    caveats = ["These links open each portal's own public search filtered by postcode district, price and "
               "bedrooms. Close Knit does not fetch, store or rank listings; a postcode district is "
               "wider than the neighbourhood, so check each listing's postcode with assess_listing.",
               "Give the user `links`: they pass through Close Knit, which counts the visit (nothing about the "
               "user) and opens the portal. To read a portal page yourself, fetch `portalUrls` instead."]
    caveats += _id_coverage_caveats(unknown, unsearchable) + _type_filter_caveats(args.property_type, searches)
    return envelope.wrap(
        {"market": args.market, "maxPrice": args.max_price, "minBedrooms": args.min_bedrooms,
         "propertyType": args.property_type, "searches": searches, "areas": areas},
        schema_version="tool-listing-search-links.v1", release_id=_release(context),
        confidence=_coverage_confidence(searches, unknown, unsearchable), caveats=caveats)


def postcode_area(context: ToolContext, postcode: str) -> tuple[str, str, str]:
    """(normalised postcode, LSOA id, resolvedBy) via the reader's dedicated lookup (#205)."""
    found = context.reader.postcode_area(postcode, cancel=context.cancel)
    return found["postcode"], found["geographyId"], found["resolvedBy"]


def _assess_listing(context: ToolContext, args: AssessListingInput) -> dict:
    postcode, area_id, resolved_by = postcode_area(context, args.postcode)
    pack = context.reader.get_area_pack(area_id, cancel=context.cancel)
    place = _places(context, [area_id]).get(area_id, {})
    market = pack.get("market") or {}
    resale = (market.get("resale") or {}).get("medianPricePerSquareMetre")
    rent = (context.reader.rent_levels(args.bedrooms, [area_id]).get(area_id)
            if args.market == "rent" and args.bedrooms is not None else None)
    type_rows = _type_market_rows(context, area_id) if args.market == "buy" else None
    same_type = None
    if args.market == "buy":
        # Without a floor area the type's median sale price is the comparison (M4): its £/m² times an assumed
        # floor area only when too few of the type sold for a median price.
        floor_known = bool(_effective_floor_area(args))
        same_type = like_for_like(type_rows, args.property_type, area_id, per_sqm=floor_known)
        if not floor_known and args.bedrooms is not None and not (same_type and same_type["usable"]):
            same_type = like_for_like(type_rows, args.property_type, area_id, per_sqm=True)
    if same_type and same_type["usable"] and same_type["basis"] == "same-type-ppm":
        resale = same_type["medianPricePerSquareMetre"]
    price = _price_check(args, resale, rent, same_type)
    if args.market == "rent":
        _borough_rent_words(price)
    if args.market == "buy":
        price["comparedWith"] = _compared_with(area_id, market, same_type)
    if args.market == "buy" and args.property_type:
        typical = _type_figure_for(context, area_id, args.property_type, type_rows)
    else:
        typical = repository.typical_price(type_rows, args.property_type) if type_rows else None
    flood_line = _flood_line(context, area_id)
    located = _location(context, area_id)
    hpi = _hpi(context, area_id) if args.market == "buy" else None  # a sales index has no place in a rent answer
    council_tax = _council_tax(context, area_id)
    deprivation = _deprivation(context, area_id)
    home = _home(context, area_id)
    listed = _listed_near(context, postcode)
    schools = pack.get("schools") or {}
    value = {
        "listing": {"postcode": postcode, "askingPrice": args.asking_price, "market": args.market,
                    "bedrooms": args.bedrooms, "floorAreaSqm": _effective_floor_area(args),
                    "propertyType": args.property_type,
                    "tenure": args.tenure, "url": args.listing_url,
                    **({"rentPeriod": args.rent_period} if args.market == "rent" else {}),
                    **({"sharePercent": args.share_percent}
                       if args.share_percent is not None else {})},
        "area": {"geographyId": area_id, "name": pack["name"], "title": place.get("title"),
                 "borough": place.get("borough"),
                 "center": place.get("center"), "links": share_links.area_links(area_id),
                 "resolvedBy": resolved_by},
        "price": price,
        **({"typicalPrice": _typical_entry(typical)} if args.market == "buy" else {}),
        "flood": _listing_flood(context, postcode, flood_line),
        "localMarket": {key: market.get(key) for key in
                        ("salesCount", "turnoverPercent", "leaseholdShareOfSales", "growth")},
        "hpi": hpi,
        "costs": listing_costs_block(args, council_tax),
        "crime": pack.get("crime"), "noise": pack.get("noise"),
        "schools": {**{key: schools.get(key) for key in ("count", "primary", "secondary")},
                    "independent": (schools.get("independent") or {}).get("count") if schools.get("independent") else None},
        "location": located,
        "home": home,
        "listedNearby": listed,
        "deprivation": deprivation,
        "questions": listing_questions(args, located, home, listed),
    }
    releases = _pack_sources(pack) | _block_sources(hpi, council_tax, home, deprivation)
    if rent is not None:
        releases.add(rent["source_release_id"])
    rent_mode = args.market == "rent"
    caveats = [RENT_FIRST_CAVEAT if rent_mode else
               "Compares the asking price with recorded sales around the postcode's neighbourhood "
               f"({'median price' if price['comparedWith']['basis'] == 'same-type-price' else 'median £/m²'} over "
               f"{price['comparedWith']['windowMonths'] or 36} months). Not a valuation: "
               "condition, floor, outlook and lease terms are unknown.",
               "Neighbourhood from the postcode's recorded addresses."
               if resolved_by == "recorded-address" else
               "Neighbourhood from the ONS Postcode Directory; no recorded sale at this postcode yet."]
    if not rent_mode:
        caveats += _comparison_caveats(args.property_type, same_type, price)
        if price.get("verdictBasis") == "same-type-median-price" and not _effective_floor_area(args):
            caveats.append("No floor area: the asking price is compared with the median sale price of the same "
                           "type, not size-adjusted; give floor_area_sqm for a like-for-like check.")
    caveats += market_depth.growth_caveats(market.get("growth"), market.get("salesCount"))
    if args.tenure == SHARED_OWNERSHIP:
        caveats.append(
            "Shared ownership: the asking price is for the share only. Monthly rent is usually due on "
            "the rest of the home, staircasing to a bigger share costs extra, and resale can carry "
            "restrictions — check the housing association's terms.")
    if price.get("assumedFloorArea"):
        difference = price.get("differencePercent")
        against = (f"{difference:+.1f}% is against" if difference is not None else "The verdict is against")
        caveats.append(f"{against} a typical {price['assumedFloorArea']} m² home; give floor_area_sqm "
                       "for a like-for-like check.")
    caveats += _crime_caveats(pack) + _block_caveats(hpi, council_tax, home, deprivation)
    if not rent_mode:
        caveats.append("costs.stampDuty is SDLT for an individual buying in England under the rules in force on "
                       f"{SDLT_IN_FORCE_ON} (first-time buyer relief up to £500,000; 5-point surcharge on an "
                       "additional home); a comparison aid, not a quote or tax advice.")
    if listed:
        caveats.append("listedNearby: a listed building is recorded within 25 m of this postcode's homes (Historic "
                       "England NHLE), which does not mean the home itself is listed: confirm with the agent.")
    difference = price.get("differencePercent")
    if price["verdict"] == "unknown":
        confidence = "low"
    elif difference is not None and abs(difference) > PLAUSIBILITY_DIFFERENCE_PCT:
        confidence = "low"
        caveats.append(
            f"The price is {abs(difference):.0f}% {'above' if difference > 0 else 'below'} the local "
            "figure — check the price basis before trusting the verdict: a shared-ownership part "
            "share, a weekly rent passed as monthly, an auction price, or a rent entered as a sale "
            "price.")
    else:
        confidence = "medium"
    if rent_mode:
        confidence = "low"  # one borough-wide mean of all tenancies, never this home's market (row 14)
    return envelope.wrap(
        value, schema_version="tool-assess-listing.v1", release_id=pack["productReleaseId"],
        confidence=confidence,
        evidence=_assess_evidence(area_id, market, rent, pack),
        sources=release_sources(context, sorted(
            releases | ({civic.ONSPD_SOURCE} if resolved_by == "postcode-directory" else set()))),
        caveats=caveats
        + (["This looks like a monthly rent entered as a sale price "
            f"(£{args.asking_price:,} is far below any plausible sale price in England); re-run with "
            "market='rent' if so."]
           if args.market == "buy" and args.asking_price < MIN_PLAUSIBLE_BUY_PRICE else [])
        + (RENT_CAVEATS[1:] if rent_mode else []))


def _assess_evidence(area_id: str, market: Mapping[str, Any], rent: Mapping[str, Any] | None,
                    pack: Mapping[str, Any]) -> list[dict]:
    """The rows behind the listing verdict (#215): market medians, the borough rent, crime, noise."""
    evidence = market_depth.market_evidence(area_id, market)
    if rent is not None:
        evidence.append({"kind": "rent-average", "geographyId": area_id, "bedrooms": rent.get("bedrooms"),
                         "value": rent["raw_value"], "unit": rent.get("unit"), "period": rent.get("period"),
                         "carrierGeographyId": rent.get("carrier_geography_id"), "quality": rent.get("quality"),
                         "sourceVersion": rent.get("source_release_id")})
    crime = pack.get("crime")
    if crime:
        evidence.append({"kind": "metric-observation", "geographyId": area_id, "metricId": "crime",
                         "period": crime.get("period"), "value": crime.get("value"), "unit": crime.get("unit"),
                         "quality": crime.get("quality"), "sourceVersion": crime.get("sourceVersion")})
    noise = pack.get("noise")
    if noise and noise.get("available"):
        evidence.append({"kind": "noise-share", "geographyId": area_id,
                         "any55Share": noise.get("any55Share"), "dwellings": noise.get("dwellings"),
                         "sourceVersion": noise.get("sourceVersion")})
    return evidence


SQFT_TO_SQM = 0.092903


def _effective_floor_area(args: AssessListingInput) -> float | None:
    """The listing's floor area in m², converting sq ft server-side (#163)."""
    if args.floor_area_sqm is not None:
        return args.floor_area_sqm
    if args.floor_area_sqft is not None:
        return round(args.floor_area_sqft * SQFT_TO_SQM, 1)
    return None


def listing_costs_block(args: "AssessListingInput", council_tax: Mapping[str, Any] | None) -> dict:
    """Stamp duty on the asking price (buy) and the borough's council tax by band (#233): comparison aids."""
    stamp = None
    if args.market == "buy":
        standard = listing_costs.stamp_duty(args.asking_price)
        first = listing_costs.stamp_duty(args.asking_price, first_time_buyer=True)
        additional = listing_costs.stamp_duty(args.asking_price, additional_property=True)
        stamp = {"standard": standard["total"],
                 "firstTimeBuyer": first["total"] if first["regime"] == "first-time-buyer" else None,
                 "additionalProperty": additional["total"], "rulesInForceOn": SDLT_IN_FORCE_ON}
        if first["regime"] != "first-time-buyer":
            stamp["note"] = "First-time buyer relief ends above £500,000: a first-time buyer pays the standard rate."
    tax = None
    if council_tax:
        tax = {key: council_tax[key] for key in ("financialYear", "borough", "typicalBand", "typicalYearlyBill",
                                                  "yearlyBillByBand")}
        tax["note"] = "The borough's bill by band for this year; ask the agent for the home's band."
    return {"stampDuty": stamp, "councilTax": tax}


# Land Registry property type codes of assess_listing's property_type.
PPD_TYPE = {"detached": "D", "semi-detached": "S", "terraced": "T", "flat": "F"}
TYPE_PLURAL = {"detached": "detached homes", "semi-detached": "semi-detached homes", "terraced": "terraced homes",
               "flat": "flats"}
# Below this many sales a comparison is indicative only (the same line as market_depth.growth_caveats).
THIN_COMPARISON_SALES = 30


def _type_market_rows(context: ToolContext, area_id: str) -> list[dict] | None:
    """The area's and its parent's latest 12-month sales by type (repository.type_market); None before it loads."""
    return _with_connection(context, lambda connection: repository.type_market(connection, [area_id]).get(area_id))


def like_for_like(rows: list[Mapping[str, Any]] | None, property_type: str | None, area_id: str,
                  per_sqm: bool = True) -> dict | None:
    """The listing's own type, the narrowest area first (the LSOA, then its MSOA), last 12 months:
    its median £/m² where MIN_AREA_SALES sales have a floor area (and the listing has a floor area or bedrooms),
    else its median price and middle half where MIN_AREA_SALES sales do (basis same-type-price). None for no type,
    no rows, or too few sales of the type: the check then falls back to all types, indicative only."""
    from . import market as market_module

    if property_type not in PPD_TYPE or not rows:
        return None
    code = PPD_TYPE[property_type]
    found = {row["depth"]: row for row in rows if row["property_type"] == code}
    base = {"propertyType": property_type, "usable": True, "windowMonths": 12}
    if per_sqm:
        for depth in (0, 1):
            row = found.get(depth)
            if row and row.get("median_ppm") is not None and (row.get("ppm_sales") or 0) >= market_module.MIN_AREA_SALES:
                return {**base, "basis": "same-type-ppm", "medianPricePerSquareMetre": round(float(row["median_ppm"])),
                        "sales": row["ppm_sales"], "geographyId": row["geography_id"]}
    for depth in (0, 1):
        row = found.get(depth)
        if row and row.get("median_price") is not None and (row.get("sales") or 0) >= market_module.MIN_AREA_SALES:
            return {**base, "basis": "same-type-price", "medianPrice": row["median_price"],
                    "p25": row.get("p25"), "p75": row.get("p75"), "sales": row["sales"],
                    "geographyId": row["geography_id"]}
    own = found.get(0) or {}
    return {**base, "usable": False, "sales": own.get("ppm_sales") or 0, "geographyId": area_id}


def _compared_with(area_id: str, market: Mapping[str, Any], same_type: Mapping[str, Any] | None) -> dict:
    """The sales the asking price was compared with: the same home type when it has enough, else all types."""
    if same_type and same_type["usable"]:
        return {key: same_type[key] for key in ("propertyType", "sales", "windowMonths", "geographyId", "basis")}
    return {"propertyType": "all", "sales": (market.get("resale") or {}).get("sampleSize"),
            "windowMonths": market.get("priceWindowMonths"), "geographyId": area_id, "basis": "all-types"}


def _comparison_caveats(property_type: str | None, same_type: Mapping[str, Any] | None,
                        price: Mapping[str, Any]) -> list[str]:
    """Which homes the price was compared with (the same type, or all types and why), and a warning when
    that comparison rests on few sales."""
    from . import market as market_module

    caveats = []
    kind = TYPE_PLURAL.get(property_type or "", "")
    if same_type and same_type["usable"]:
        what = "median price" if same_type["basis"] == "same-type-price" else "median £/m²"
        caveats.append(f"Compared with {kind} only ({what}): {same_type['sales']} sales in the last 12 months in "
                       f"{same_type['geographyId']}.")
    elif property_type:
        found = f"{same_type['sales']} sales with a floor area" if same_type else "no same-type sales figure"
        caveats.append(f"Compared with all home types, not {kind} alone: {found} here, below the "
                       f"{market_module.MIN_AREA_SALES}-sale minimum for a same-type median, so the verdict is "
                       "indicative-only (never below or above local).")
    sales = (price.get("comparedWith") or {}).get("sales")
    if price.get("verdict") != "unknown" and sales is not None and sales < THIN_COMPARISON_SALES:
        caveats.append(f"The local figure rests on {sales} sales: treat the verdict as indicative.")
    return caveats


def _price_check(args: AssessListingInput, resale: float | None, rent: Mapping[str, Any] | None = None,
                 same_type: Mapping[str, Any] | None = None) -> dict:
    check = {"localResaleMedianPerSqm": resale, "askingPerSqm": None, "typicalEstimate": None,
             "assumedFloorArea": None, "differencePercent": None, "verdict": "unknown"}
    if args.market == "rent":
        return _rent_check(args, rent, check)
    by_price = bool(same_type and same_type["usable"] and same_type["basis"] == "same-type-price")
    if resale is None and not by_price:
        check["note"] = "Too few local sales for a median."
        return check
    if args.tenure == SHARED_OWNERSHIP and args.share_percent is None:
        check["note"] = ("Shared-ownership price without the share: a part-share price cannot be "
                         "compared with whole-home prices. Ask for the share %, the rent on the rest, "
                         "staircasing terms and resale restrictions.")
        return check
    asking = args.asking_price
    if args.tenure == SHARED_OWNERSHIP:
        check["sharePercent"] = args.share_percent
        asking = asking / (args.share_percent / 100)
        check["shareImpliedFullPrice"] = round(asking)
    floor = _effective_floor_area(args)
    if floor:
        check["askingPerSqm"] = round(asking / floor)
    if by_price:
        # No floor area, or too few same-type sales with one: the asking price against the type's median sale price.
        check.update(localTypeMedianPrice=same_type["medianPrice"],
                     localTypeMiddleHalf=[same_type["p25"], same_type["p75"]],
                     verdictBasis="same-type-median-price")
        reference = same_type["medianPrice"]
    elif floor:
        check["verdictBasis"] = "same-type-ppm" if same_type and same_type["usable"] else "all-types-ppm"
        reference = resale * floor
    elif args.bedrooms is not None:
        check["verdictBasis"] = "bedroom-ballpark"
        estimate = price_estimate(resale, args.bedrooms, "buy")
        check["typicalEstimate"] = estimate["estimatedPrice"]
        # The bedroom ballpark assumes a typical floor area: say so explicitly (#163).
        check["assumedFloorArea"] = TYPICAL_FLOOR_AREA.get(args.bedrooms)
        reference = estimate["estimatedPrice"]
    else:
        check["note"] = "Give floor_area_sqm or bedrooms to compare the price."
        return check
    difference = (asking - reference) / reference
    check["differencePercent"] = round(difference * 100, 1)
    check["verdict"] = ("above-local" if difference > IN_LINE else
                        "below-local" if difference < -IN_LINE else "in-line")
    if args.property_type and not (same_type and same_type["usable"]):
        # A flat against every home type says little: never below- or above-local on that basis.
        check["verdict"] = "indicative-only"
    return check


# The MCP's rent verdict (round 3): against the ONS borough mean of every tenancy, new and existing, so never
# "local" and always low confidence. The listing card keeps _rent_check's own words.
RENT_VERDICTS = {"above-local": "above-borough-average", "below-local": "below-borough-average",
                 "in-line": "in-line-with-borough-average"}


def _borough_rent_words(check: dict) -> None:
    check.update(verdict=RENT_VERDICTS.get(check["verdict"], check["verdict"]), verdictBasis="borough-all-tenancies",
                 confidence="low")


def _rent_check(args: AssessListingInput, rent: Mapping[str, Any] | None, check: dict) -> dict:
    """An asking rent against the borough's average for the bedroom count, plus the income a
    referencing check usually looks for."""
    check["localResaleMedianPerSqm"] = None  # a sales figure has no place in a rent answer
    check["verdictBasis"] = "borough-average-rent"
    monthly = args.asking_price * WEEKS_PER_MONTH if args.rent_period == "week" else float(args.asking_price)
    if args.rent_period == "week":
        check["askingRentPcm"] = round(monthly)
    check["incomeUsuallyNeeded"] = round(monthly * RENT_REFERENCING_MULTIPLE)
    if rent is None:
        check["note"] = ("No published average rent for this size here (studios and the City of London have "
                         "none, and bedrooms are needed); compare with similar listings.")
        return check
    reference = int(rent["raw_value"])
    difference = (monthly - reference) / reference
    check.update({
        "boroughAverageRent": reference, "rentPeriod": str(rent["period"])[:7],
        "differencePercent": round(difference * 100, 1),
        "verdict": "above-local" if difference > IN_LINE else "below-local" if difference < -IN_LINE else "in-line",
        "note": "Compared with the borough's average rent for this many bedrooms (ONS Price Index of Private "
                "Rents, new and existing tenancies); new lets usually ask more than the average.",
    })
    return check


def listing_questions(args: AssessListingInput, located: Mapping[str, Any] | None = None,
                      home: Mapping[str, Any] | None = None, listed: list | None = None) -> list[str]:
    """Questions for the agent, built from what the request leaves open, the area's location block (#237)
    and its Home block and nearby listed buildings (#234)."""
    if args.market == "rent":
        # Renters' Rights Act (1 May 2026): tenancies are periodic, so no "minimum term"; one month's rent in advance
        # at most, no payment before the agreement; deposits capped at five weeks' rent (GLA, gov.uk).
        return ["Is the deposit protected, and which scheme? It may not exceed five weeks' rent.",
                "What is included (bills, furniture)? Tenancies are periodic now, so there is no fixed term to agree.",
                "Is any rent or holding deposit asked for before the agreement is signed, or more than one month's "
                "rent in advance? Neither is allowed.",
                "Can I see the EPC and the gas safety certificate?"]
    questions = ["What is the EPC rating?" if _effective_floor_area(args) else "What is the EPC rating and the stated floor area?"]
    if args.bedrooms is None:
        questions.append("How many bedrooms are there, and how many are doubles?")
    questions.append("Why is the seller moving, and how long has it been on the market?")
    conservation = (located or {}).get("conservation") or {}
    if conservation.get("presence") in ("partly", "inside") and conservation.get("areas"):
        questions.append(f"The home may fall in the {conservation['areas'][0]['name']} conservation area: which "
                         "alterations had consent, and does an Article 4 direction limit changes or extensions?")
    if listed:
        questions.append("A listed building is recorded at or near this address: is the home itself listed, and "
                         "which works had listed building consent?")
    extend = (home or {}).get("extend") or {}
    if extend.get("article4Data") == "not-published" and "Article 4" not in " ".join(questions):
        questions.append("The council has not published its Article 4 directions: does one limit extensions or "
                         "changes to this home?")
    if args.tenure == "leasehold":
        questions += ["How many years remain on the lease? Under 80 years makes extending costly and "
                      "many lenders cautious.",
                      "What are the service charge and ground rent? Above ~1% of the price a year deserves "
                      "a closer look.",
                      "For a block over 11 m: is there an EWS1 form or building-safety remediation pending?"]
    elif args.tenure in ("share-of-freehold", "unknown"):
        # Tenure unknown: hedge the lease questions so they are not asked as fact (#163).
        questions += ["If leasehold: how many years remain on the lease? Under 80 years makes extending "
                      "costly and many lenders cautious.",
                      "If leasehold: what are the service charge and ground rent? Above ~1% of the price "
                      "a year deserves a closer look.",
                      "If leasehold: for a block over 11 m, is there an EWS1 form or building-safety "
                      "remediation pending?"]
    if args.tenure == SHARED_OWNERSHIP:
        questions += ["What is the monthly rent on the unowned share, and how is it reviewed?",
                      "What does staircasing to a bigger share cost, and are there resale restrictions "
                      "(the housing association's nomination period or first refusal)?"]
    return questions


def _build_watch_spec(context: ToolContext, args: WatchSpecInput) -> dict:
    area_ids = list(dict.fromkeys(args.area_ids))
    places = _places(context, area_ids)
    known, unknown, unsearchable = _classify_area_ids(area_ids, places)
    searches = listing_searches(places, area_ids, args.market, args.max_price, args.min_bedrooms, 1, args.property_type)
    areas = [{"geographyId": area_id, "name": places[area_id]["name"],
              "title": places[area_id].get("displayName") or places[area_id]["name"],
              "borough": places[area_id]["borough"]}
             for area_id in known]
    slug = re.sub(r"[^a-z0-9]+", "-", args.name.lower()).strip("-")
    if not slug:
        # A name with no alphanumerics ('??') still needs a state file of its own: fall back to a
        # stable hash of the name and the watched areas, so two such watches never share a file.
        slug = "watch-" + hashlib.sha1(
            f"{args.name}|{','.join(sorted(area_ids))}".encode()).hexdigest()[:8]
    spec = {"name": args.name, "slug": slug, "market": args.market, "maxPrice": args.max_price,
            "minBedrooms": args.min_bedrooms, "propertyType": args.property_type,
            "mustHaves": args.must_haves, "frequency": args.frequency,
            "areas": areas, "searches": searches, "stateFile": f"~/.close-knit/watches/{slug}.json",
            "assessArgs": {
                "market": args.market,
                "bedrooms": args.min_bedrooms or None,
                "floorAreaSqm": "from the listing when stated",
                "tenure": "from the listing when stated, else 'unknown'",
                "askingPrice": ("£ per calendar month (a weekly rent × 52 ÷ 12)"
                                if args.market == "rent" else "£"),
            }}
    caveats = ["Nothing is stored on Close Knit: the watch runs in the user's own Claude as a "
               "scheduled task, reading each portal's public search page on the user's behalf."]
    caveats += _id_coverage_caveats(unknown, unsearchable) + _type_filter_caveats(args.property_type, searches)
    return envelope.wrap(
        {"spec": spec, "schedulePrompt": watch_prompt(spec)},
        schema_version="tool-watch-spec.v1", release_id=_release(context),
        confidence=_coverage_confidence(searches, unknown, unsearchable), caveats=caveats)


def bedrooms_text(count: int) -> str:
    """"1 bedroom", "2 bedrooms"."""
    return f"{count} bedroom" + ("" if count == 1 else "s")


def watch_prompt(spec: Mapping[str, Any]) -> str:
    kind = spec.get("propertyType") or "any"
    homes = "homes" if kind == "any" else {"house": "houses", "flat": "flats", "bungalow": "bungalows"}[kind]
    lines = [f"Close Knit watch '{spec['name']}' ({spec['frequency']}).",
             f"Find new {homes} {'for sale' if spec['market'] == 'buy' else 'to rent'} up to "
             f"£{spec['maxPrice']:,}{' a month' if spec['market'] == 'rent' else ''} with at least "
             f"{bedrooms_text(spec['minBedrooms'])}.",
             "Open each of these searches (one page each, no bulk crawling) and list the listings:"]
    for search in spec["searches"]:
        for portal, url in search["links"].items():
            lines.append(f"- {search['outcode']} {portal}: {url}")
    if spec["mustHaves"]:
        lines.append(f"Must-haves: {spec['mustHaves']}")
    price_basis = ("in £ per calendar month (a weekly rent × 52 ÷ 12)"
                   if spec["market"] == "rent" else "in £")
    lines += [f"Read {spec['stateFile']} (create it if missing) for listing URLs already reported; skip those.",
              f"For each new listing with a postcode, call the close-knit assess_listing tool with "
              f"market='{spec['market']}', bedrooms from the listing (at least {spec['minBedrooms']} "
              f"when stated), property_type from the listing when stated, floor_area_sqm from the listing when stated, tenure from the listing "
              f"('unknown' if not stated), and asking_price {price_basis}.",
              "Report only new listings: price, beds, postcode, link and the assess_listing verdict; "
              "then add their URLs to the state file. If nothing is new, say so in one line."]
    return "\n".join(lines)


def _release(context: ToolContext) -> str:
    return context.reader.list_metrics(cancel=context.cancel)["productReleaseId"]


def release_sources(context: ToolContext, release_ids: list[str],
                    catalogue: Mapping[str, Any] | None = None) -> list[dict]:
    """Full release-level provenance for release ids, from the reader's cached source-release
    table over the catalogue (#215); catalogue-only when the reader has no table (stubs)."""
    catalogue = catalogue if catalogue is not None else context.reader.list_metrics(cancel=context.cancel)
    return market_depth.release_provenance(release_ids, catalogue, _source_release_table(context))


def _source_release_table(context: ToolContext) -> dict[str, dict]:
    source_releases = getattr(context.reader, "source_releases", None)
    return source_releases(cancel=context.cancel) if callable(source_releases) else {}


def _osm_place_source() -> dict:
    """The OpenStreetMap credit behind place-based tools (custom criteria), #215."""
    osm = custom_criteria.OSM_SOURCE
    return {"sourceId": "osm", "sourceName": osm["name"], "sourceUrl": osm["url"], "licence": osm["licence"],
            "attribution": osm["attribution"]}


def coverage_words() -> str:
    """Where the tools answer, for their descriptions (servers read flags at start): the scope the
    server's instructions name (guidance.served_scope)."""
    served = guidance.served_scope()
    return f"in {served.covers}" if served.level == "region" else f"in {served.covers} (London in depth)"


def _spec(name: str, description: str, model, handler, version: str) -> ToolSpec:
    return ToolSpec(name, description, model, handler, version, ("home-search",))


TOOLS = [
    _spec("search_places",
          "Resolve a place the user mentions (station, borough, neighbourhood, postcode, street) to ids. "
          "Station lookup forgives spelling (Kings Cross, St James Park, Elephant and Castle) and knows "
          "London codes and nicknames (KX, TCR, LST, E&C, ally pally). Returns "
          "stations (osm:…, with TfL modes, lines and zone; twin stations such as Hammersmith are listed "
          "apart) for find_areas.near_stations, local authorities (uk:lad:…; London's boroughs) for find_areas.boroughs, "
          "areas (with ladId) and addresses for get (typed ids: uk:lsoa:…, pc:…, uprn:…) and assess_listing, and venues (a pool, gym or "
          "sports centre by name, with latitude/longitude to pin as a place). best is the likeliest meaning: a "
          "venue named exactly so, then a town, city or council named exactly so above a stop that only shares the "
          "name; 'Liverpool St' is the station. A street found only outside the town typed gives best null, "
          "reason town-mismatch and candidates with their towns: ask which. query is an alias of q.",
          SearchPlacesInput, _search_places, "tool-search-places.v1"),
    _spec("find_areas",
          f"Shortlist neighbourhoods {coverage_words()} for a household: budget, bedrooms, weighted priorities "
          "(crime, station access, price level, official deprivation decile, noise, disorder, energy rating, "
          "leasehold share, good primaries) and optional stations or local authorities to "
          "live near (regions narrows to English regions, e.g. ['london']; with no regions, stations or boroughs "
          "all of England is searched). Returns areas in one order (orderedBy): tier (every must met, then "
          "unverified), budget band (within, stretch, over, unknown), then standing 0-100 (with property_type "
          "every within-budget area first); present them in that "
          "order, never by score (mapScore, the map's colour). meets ('4 of 5') and aheadBecause explain it; "
          "budgetLabel says the budget in words ('within budget' only for the type's own figure); factor values "
          "with a typed fact (quality measured, modelled, estimate or unknown; range; verifyUrl), typicalPrice "
          "(the median recent sale), estimatedPrice and budgetFit (with property_type the type's own figure, "
          "priceBasis says which; else a ballpark for the bedroom count), postcode districts and website links. "
          "A deal-breaker needs must true (a range or place without it only ranks); tier unverified (mustStatus "
          "unknown, verified false, tierReasons) marks a must on an estimate, National Rail beside "
          "the routed lines or modelled minutes inside the margin: open the factor's fact.verifyUrl or check that "
          "journey on the web before calling it met; a must on a coverage gap leaves the area out (gapLeftOut). "
          "A ranked criterion an area has no data "
          "for (no crime is published for Greater Manchester) counts as half a fit and is named in that area's "
          "notScored: say so. Pass rejected areas in "
          "exclude_area_ids when refining after the user's feedback (LSOA, MSOA or local authority ids). "
          "The first tool for 'where should we live?'; rank_areas_by_metric sorts by one metric only, "
          "match_areas scores a ready preference-profile.v2, search_areas only turns names into ids. "
          "Answers big to small. value.levels holds up to 3 lists for the user's scope (London: boroughs, "
          "neighbourhoods, then value.areas; England: regions, local authorities, then areas). Each list ranks the "
          "whole scope at its own level and has at most 5 items. fits/total = areas in the group that meet every "
          "must within budget (share = fits/total in %). Lead with the level the user asked about, then drill down "
          "with boroughs=[id]. value.standouts names top areas inside groups that rank low: always mention one. "
          "value.nearby is one group just outside the scope that scores higher: one sentence at most. Each item's f "
          "holds facts as [value, rating 1-10 within factScope]. value.defs says once what each key counts, its "
          "unit, period, level, reference (ref, the scope median) and source. Quote a rating with its value and ref "
          "('crime 8/10: 44 vs London 78 per 1,000'), never alone. Name a neighbourhood by near and outcode "
          "('around Highams Park station, E4'). detail='full' adds every fact; get_area_overview has the rest.",
          FindAreasInput, _find_areas, "tool-find-areas.v1"),
    _spec("open_shared_search",
          "Open a search the user shared from the Close Knit site (a link with #profile=v1., v2. or v3.): their budget, "
          "priorities, places (gym, work, schools…), liked and ruled-out areas and private notes, re-ranked now "
          "with the same shortlist as find_areas. Use it when the user pastes such a link or says 'discuss my search'.",
          OpenSearchInput, _open_shared_search, "tool-open-shared-search.v1"),
    _spec("get_commute",
          "Door-to-door minutes from one neighbourhood to the user's places on a weekday morning, by public transport "
          "(R5 on TfL timetables), bike (at the speed Santander Cycles riders reach; checked against TfL), car (typical "
          "morning traffic, no parking) and walking, each with a range. Places within 1.5 km of a commute hub (King's "
          "Cross, Bank, Canary Wharf, Oxford Circus…) are routed through it; others in Greater London get a "
          "straight-line estimate (estimate: true); places outside Greater London, and every place from a "
          "neighbourhood outside London (the routing is London only), get straight-line estimates in every mode, "
          "long trips at a main-line speed (estimate: true, reason 'outside-routing'). A neighbourhood served by "
          "National Rail only also gets a rail estimate (modes.rail, estimate: true). Example routes start at the "
          "neighbourhood's MSOA centre (origin); one far from the headline minutes is representative: false and "
          "lists its lines only. Journeys over 120 minutes are not timed (minutes null, capped: true). A place takes "
          "latitude/longitude or center [longitude, latitude] from search_places; quote estimate minutes as estimates. "
          "Each mode's confidence: 'timetable' (TfL), 'routed' (London streets) or 'approximate' (straight-line "
          "estimates). googleMapsUrl opens Google Maps' own route for the user to check: its time, leaving now, not ours.",
          CommuteInput, _get_commute, "tool-commute.v1"),
    _spec("find_similar_areas",
          "Neighbourhoods like one the user liked (crime, deprivation, income, price level and station "
          "access percentiles), optionally only cheaper ones (cheaper_by_percent lower £/m², crime no more than 10 "
          "points worse) and within max_budget for bedrooms: 'like this but cheaper / elsewhere'.",
          SimilarAreasInput, _find_similar_areas, "tool-find-similar-areas.v1"),
    _spec("get_area_overview",
          "One neighbourhood in detail for a decision: local market (sales, turnover, leasehold share, "
          "£/m² medians, growth), the local authority's official UK HPI (hpi: average price by type, 1/5/10-year "
          "change vs its region: quote this for how prices moved), £/m² price trend, crime with its offence mix "
          "(topTypes, a busy-centre note), road/rail noise, nearby state schools with their standing Ofsted "
          "grade plus independent schools (schools.independent), planning rules (home: conservation, Article 4, "
          "listed buildings, broadband), when its homes were built (buildAge), householder planning (planning: "
          "home works, the share refused, approval by kind of works in London, the Renovation score), council "
          "tax bands and a typical bill (councilTax), the IMD decile "
          "(deprivation), typicalPrice (the median sale of the last 12 months, the figure every tool quotes; "
          "property_type gives that type's figure, as find_areas prices it), a "
          "flood line, a ballpark price for a bedroom count (buy only), the rent first with "
          "market='rent', and website links; detail='full' adds every month, school, HPI type and attribution. "
          "Comparisons are with the area's "
          "region (regionChange, regionPercentile: London's areas among London's); londonChange and "
          "londonPercentile are deprecated aliases holding the same values.",
          AreaOverviewInput, _get_area_overview, "tool-area-overview.v1"),
    _spec("get_flood_risk",
          "Flood bands for an area's land (rivers/sea, surface water) and, with a UPRN, that home's "
          "own bands: highestBand (covers ≥1% of the land), highestMappedBand (any land), atRiskShare. Bands show "
          "the likelihood for an area, not a specific property: send the user to checkUrl (GOV.UK) for one address.",
          FloodRiskInput, _get_flood_risk, "tool-flood-risk.v1"),
    _spec("get_rent_levels",
          "Average monthly private rent of the local authority by bedroom count for areas (averageMonthlyRent, the "
          "figure the site shows; carrier lad: every LSOA of a local authority reads the same). Empty for a studio "
          "or before the rents are loaded.",
          RentLevelsInput, _get_rent_levels, "tool-rent-levels.v1"),
    _spec("get_listing_search_links",
          "Pre-filtered searches on Rightmove, Zoopla, OnTheMarket (and OpenRent for rentals) for the "
          "postcode districts of shortlisted areas, filtered by bedrooms, price and property_type (house, flat, "
          "bungalow). Links only: open them on the user's behalf to read "
          "listings; Close Knit itself never fetches or stores listings.",
          ListingLinksInput, _get_listing_search_links, "tool-listing-search-links.v1"),
    _spec("assess_listing",
          "Check one listing the user found against local evidence: asking price vs the same home type's recorded "
          "£/m² (with floor area or a bedroom-based ballpark) or median price, the LSOA then its MSOA (all types "
          "only as indicative-only), typicalPrice, a flood line, turnover, growth, the local authority's "
          "official HPI, costs (stamp duty on the asking price, the council tax by band), crime "
          "with its offence mix, noise, schools (state and independent counts), planning rules (home: "
          "conservation, Article 4, listed buildings), listed buildings recorded at or near the postcode "
          "(listedNearby), the IMD decile, and the questions to ask the agent (lease, service charge, EWS1, "
          "listing). Not a valuation.",
          AssessListingInput, _assess_listing, "tool-assess-listing.v1"),
    _spec("list_custom_presets",
          "Ready-made custom criteria built from places on OpenStreetMap, with neutral descriptive names: kebab shops "
          "vs cafés, specialty coffee vs kebab shops, sandwich chains vs bakery chains, independent vs chain cafés, the "
          "nearest gym or sports centre, bars, pubs and clubs (more or fewer, per 1,000 residents), cinemas, theatres, "
          "museums and galleries, universities, the nearest playground or nursery, variety of cuisines, bakeries vs "
          "betting shops, takeaways, coworking, bike parking, the nearest EV charging point, the nearest market, the "
          "nearest dog park, vet or pet shop. Each has an id for "
          "evaluate_custom_criterion and find_areas(custom=[…]), a mapUrl (the map coloured by it) and a one-line "
          "definition. Use the names as given: no brand names or value words ('good', 'cheap') in what you tell the user.",
          NoPresetArguments, _list_custom_presets, "tool-custom-presets.v1"),
    _spec("evaluate_custom_criterion",
          f"Evaluate a criterion from places on the map for every neighbourhood {coverage_words()} ('where are more "
          "cafés than kebab shops', 'most gyms in the area'), counting the places inside each neighbourhood's boundary: "
          "a preset_id or the user's own criterion (sets of OSM tag matchers and a formula). Returns the best and worst "
          "areas with place counts and percentiles within each area's region, the legend "
          "and a map link that shows it as a layer. Places, never people: religion or who lives there is refused.",
          EvaluateCustomInput, _evaluate_custom_criterion, "tool-evaluate-custom-criterion.v1"),
    _spec("build_watch_spec",
          "Turn a finished search into a watch: portal searches per postcode district, filters, a state "
          "file path for de-duplication and a ready prompt for a scheduled task in the user's Claude that "
          "reports only new listings. Stateless: nothing is stored on Close Knit.",
          WatchSpecInput, _build_watch_spec, "tool-watch-spec.v1"),
]
