"""Custom school ranking (issue #197): the user weights school measures, picks a pool and filters, and gets a ranking.

A request names 1-8 criteria, each a measure with a weight of 1-5, a direction (higher or lower is better) and an
optional must range, plus a pool (near a point, one council, one region, or England), an optional phase, the
Schools filter v2 text (school_filter.py, the map's `?schools=` value) and a cohort minimum.

Schools are scored by the weighted mean of their per-criterion percentiles within the pool (0-100, direction-aware,
ties share the best percentile). A missing value is never a zero: the score renormalises over the criteria the school
has, and the missing ones are listed on the school; a school with figures for under half the criteria weight is
counted as unscored, not ranked.
A must range is a filter: it drops schools outside it and those without a value (it cannot vouch for them). Every
value carries its year and source release.

Independent schools are never ranked with state schools: the pool's independent schools come back as a separate,
unranked group.

Pupil-mix measures (free school meals, EAL, SEN support, EHC plans, the girls/boys shares) describe who a school
serves. They rank only with CLOSE_KNIT_SCHOOL_PUPIL_MIX_RANKED on (FLAGS.md); off, a criterion naming one is kept in
the answer with `withheld: true` and scores nothing, and its must range is ignored.

The web (POST /api/v1/schools/rank) and the MCP tool rank_schools both call EvidenceReader.rank_schools, so their
orders are identical by construction.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from pydantic import Field, ValidationError

from . import coverage, envelope, feature_flags, schools, verify_links
from .scope import current as current_scope
from .toolspec import InvalidToolArguments, StrictInput, ToolContext, ToolSpec

SCHEMA_VERSION = "school-rank.v1"
PUPIL_MIX_FLAG = "CLOSE_KNIT_SCHOOL_PUPIL_MIX_RANKED"
PUPIL_MIX_MEASURE_IDS = frozenset({
    "census-fsm6-percent", "census-eal-percent", "census-sen-support-percent", "census-ehcp-percent",
    "census-girls-percent", "census-boys-percent",
})
# The headline measures a trend is built on: the slope over each school's latest 3 published years.
TREND_BASES = ("ks2-rwm-expected", "ks4-attainment8", "ks5-alevel-aps")
TREND_YEARS = 3

# Cohort guard rails: 30 by default (schools._MIN_COHORT, the map's), down to 10 with a warning, never below 10.
DEFAULT_MIN_COHORT = 30
MIN_MIN_COHORT = 10
DEFAULT_RADIUS_KM = 1.5
# A school is ranked only with figures for at least half the criteria weight: one strong figure must not top
# schools that have them all (a primary on a secondary's measures, a school missing most of the criteria).
MIN_COVERAGE = 0.5
DEFAULT_LIMIT = 50
MAX_LIMIT = 200
# How many independent schools and exclusions the answer lists by name (the counts are always whole).
LISTED_INDEPENDENT = 50
# A ranked row's Ofsted fields (row key, standing_inspections key): grade None is a report card or graded areas.
INSPECTION_FIELDS = (("grade", "grade"), ("inspectionFramework", "framework"), ("inspectionDate", "inspectionDate"),
                     ("latestVisitDate", "latestVisitDate"), ("latestVisitOutcome", "latestVisitOutcome"),
                     ("inspectionNote", "note"))
LISTED_EXCLUDED = 20

POOLS = ("near", "council", "region", "england")
PHASES = ("primary", "secondary", "all")

NO_PLACE_WORDING = ("A ranking orders published figures; it never promises a school place. "
                    "Admissions follow each school's published criteria.")
RELATIVE_WORDING = ("Scores are percentiles within this pool for these criteria: they compare published figures, "
                    "not schools.")


def pupil_mix_ranked() -> bool:
    return feature_flags.school_pupil_mix_ranked()


@dataclass(frozen=True)
class RankableMeasure:
    id: str
    label: str
    unit: str
    kind: str  # observation | trend | ofsted | parent-view | admissions | workforce | finance | capacity
    default_direction: str  # higher | lower
    description: str

    @property
    def pupil_mix(self) -> bool:
        return self.id in PUPIL_MIX_MEASURE_IDS


def _observation_measures() -> list[RankableMeasure]:
    """Every numeric school measure; the A-level grade is a word (its points score is ks5-alevel-aps)."""
    return [RankableMeasure(kind, label, unit, "observation", "lower" if kind.startswith("absence") else "higher",
                            f"{label}, the latest published year.")
            for kind, (label, unit) in schools.SCHOOL_MEASURE_LABELS.items() if unit != "grade"]


def _derived_measures() -> list[RankableMeasure]:
    trends = [RankableMeasure(f"trend-{base}", f"Trend: {schools.SCHOOL_MEASURE_LABELS[base][0]}",
                              schools.SCHOOL_MEASURE_LABELS[base][1], "trend", "higher",
                              "Change per year over the school's latest 3 published years (least-squares slope); "
                              "positive is improving.")
              for base in TREND_BASES]
    return trends + [
        RankableMeasure("ofsted-legacy-overall", "Ofsted overall grade (legacy)", "grade", "ofsted", "higher",
                        "The standing legacy overall grade, Outstanding 4 to Inadequate 1. A school whose standing "
                        "inspection is a report card has no value: the two frameworks are never blended."),
        RankableMeasure("ofsted-report-card-lowest", "Ofsted report card: lowest grade", "grade", "ofsted", "higher",
                        "The lowest area grade of the newest report card, Exceptional 5 to Urgent improvement 1. "
                        "A school without a report card has no value: the two frameworks are never blended."),
        RankableMeasure("parent-view-happy", "Parent View: child is happy (%)", "percent", "parent-view", "higher",
                        "Ofsted Parent View: parents who agree their child is happy at the school (10+ responses)."),
        RankableMeasure("parent-view-recommend", "Parent View: would recommend (%)", "percent", "parent-view",
                        "higher", "Ofsted Parent View: parents who would recommend the school (10+ responses)."),
        RankableMeasure("admissions-first-choice-not-offered", "First choices not offered (%)", "percent",
                        "admissions", "lower",
                        "First-preference applications without an offer, latest admissions round. A demand signal, "
                        "not a quality measure."),
        RankableMeasure("workforce-pupils-per-teacher", "Pupils per teacher", "pupils", "workforce", "lower",
                        "Full-time-equivalent pupils per full-time-equivalent teacher, latest workforce census."),
        RankableMeasure("workforce-pupils-per-adult", "Pupils per adult", "pupils", "workforce", "lower",
                        "Full-time-equivalent pupils per full-time-equivalent adult in school, latest census."),
        RankableMeasure("finance-income-per-pupil", "Income per pupil (£)", "gbp", "finance", "higher",
                        "Total income per full-time-equivalent pupil, latest accounts."),
        RankableMeasure("finance-spend-per-pupil", "Spend per pupil (£)", "gbp", "finance", "higher",
                        "Total expenditure per full-time-equivalent pupil, latest accounts."),
        RankableMeasure("finance-reserve-per-pupil", "Revenue reserve per pupil (£)", "gbp", "finance", "higher",
                        "Revenue reserve per full-time-equivalent pupil, latest accounts."),
        RankableMeasure("capacity-use", "Pupils as a share of capacity (%)", "percent", "capacity", "higher",
                        "Pupils on roll as a share of the published capacity (GIAS); over 100% is over capacity."),
    ]


RANKABLE_MEASURES: tuple[RankableMeasure, ...] = tuple(_observation_measures() + _derived_measures())
BY_ID = {measure.id: measure for measure in RANKABLE_MEASURES}
# find_areas' school measure spellings (ks2RwmExpected), so an agent can pass the same name to both tools.
MEASURE_ALIASES = {key.lower(): kind for kind, key in schools.POINT_MEASURES.items()}
LSOA_ID_PATTERN = r"^uk:lsoa:E\d{8}$"
DISTANCE_CAVEAT = ("metres are straight-line from the neighbourhood's centre point to the school, not a walking "
                   "route and not an admissions distance.")


def resolve_measure(name: str) -> RankableMeasure | None:
    """A measure by its id, or by find_areas' spelling (ks2RwmExpected, ks2_rwm_expected)."""
    key = name.strip().lower().replace("_", "-")
    return BY_ID.get(key) or BY_ID.get(MEASURE_ALIASES.get(key.replace("-", ""), ""))


class CriterionInput(StrictInput):
    measure: str = Field(description="[id] Measure id from list_school_measures, e.g. ks4-attainment8 (find_areas' "
                                     "spellings such as ks2RwmExpected work too).")
    weight: int = Field(default=3, ge=1, le=5, description="[rank weight] Importance 1-5.")
    direction: str = Field(default="", description="[rank weight] 'higher' or 'lower' is better; blank takes the measure's default.")
    must_min: float | None = Field(default=None, description="[filter: range] Must be at least this (a filter, no weight).")
    must_max: float | None = Field(default=None, description="[filter: range] Must be at most this (a filter, no weight).")


class RankSchoolsInput(StrictInput):
    criteria: list[CriterionInput] = Field(min_length=1, max_length=8, description="[rank weight] 1-8 weighted criteria.")
    pool: str = Field(default="region", description="[scope] near | council | region | england.")
    area_id: str | None = Field(default=None, pattern=LSOA_ID_PATTERN,
                                description="[id] A neighbourhood (LSOA) from find_areas, e.g. uk:lsoa:E01000951: every "
                                            "school gets metres from it; the near pool centres on it without lat/lng.")
    lat: float | None = Field(default=None, description="[scope] near pool: latitude.")
    lng: float | None = Field(default=None, description="[scope] near pool: longitude.")
    radius_km: float = Field(default=DEFAULT_RADIUS_KM, ge=0.2, le=5.0, description="[scope] near pool: radius, 0.2-5 km.")
    council: str | None = Field(default=None, description="[scope] council pool: the local authority's whole name, any case, e.g. Ealing.")
    region: str = Field(default=coverage.LONDON_REGION, description="[scope] region pool: region code (London E12000007).")
    phase: str = Field(default="all", description="[filter: exact] primary | secondary | all.")
    filter: str = Field(default="on", max_length=160,
                        description="[filter: exact] Schools filter text as the map's ?schools= (on = every school), e.g. t.s_o.out.good")
    min_cohort: int = Field(default=DEFAULT_MIN_COHORT, description="[filter: range] Cohort minimum for results, 10-100.")
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT, description="[paging] Ranked schools returned, 1-200.")


def list_measures() -> dict:
    """school-measures.v1: the rankable measure catalogue (small; not the school card contract)."""
    ranked = pupil_mix_ranked()
    return {
        "schemaVersion": "school-measures.v1",
        "measures": [{"id": m.id, "label": m.label, "unit": m.unit, "kind": m.kind,
                      "defaultDirection": m.default_direction, "pupilMix": m.pupil_mix,
                      "rankable": ranked or not m.pupil_mix, "description": m.description}
                     for m in RANKABLE_MEASURES],
        "pools": list(POOLS),
        "withheld": [] if ranked else ["pupilMixRanked"],
    }


def validate_rank_request(payload: Mapping[str, Any]) -> dict:
    """The request checked and resolved; raises InvalidToolArguments (400) with a plain reason."""
    if not isinstance(payload, Mapping):
        raise InvalidToolArguments("the rank request must be a JSON object")
    try:
        args = RankSchoolsInput.model_validate(dict(payload))
    except ValidationError as error:
        raise InvalidToolArguments("; ".join(
            f"{'.'.join(str(p) for p in item['loc']) or '<root>'}: {item['msg']}" for item in error.errors())) from error
    if args.pool not in POOLS:
        raise InvalidToolArguments(f"pool must be one of {', '.join(POOLS)}")
    if args.phase not in PHASES:
        raise InvalidToolArguments(f"phase must be one of {', '.join(PHASES)}")
    served = current_scope()
    if args.pool == "near":
        if (args.lat is None or args.lng is None) and args.area_id is None:
            raise InvalidToolArguments("the near pool needs lat and lng, or area_id")
        if args.lat is not None and args.lng is not None and not served.contains(args.lat, args.lng):
            raise InvalidToolArguments(f"that point is outside {served.covers}")
    if args.pool == "council" and not (args.council or "").strip():
        raise InvalidToolArguments("the council pool needs council (a local authority's name, e.g. Ealing)")
    if args.pool == "region":
        if args.region not in coverage.REGIONS:
            raise InvalidToolArguments("region must be a region code, e.g. E12000007 (London)")
        if served.regions is not None and args.region not in served.regions:
            raise InvalidToolArguments(f"{coverage.REGIONS[args.region]} is outside {served.covers}")
    if args.pool == "england" and served.regions is not None:
        raise InvalidToolArguments(f"the england pool needs England coverage; this service covers {served.covers}")
    if not MIN_MIN_COHORT <= args.min_cohort <= 100:
        raise InvalidToolArguments(f"min_cohort must be {MIN_MIN_COHORT}-100: below {MIN_MIN_COHORT} a figure means little")
    from . import school_filter

    try:
        school_filter.parse(args.filter)
    except ValueError as error:
        raise InvalidToolArguments(f"invalid filter: {error}") from error
    criteria, seen = [], set()
    for criterion in args.criteria:
        measure = resolve_measure(criterion.measure)
        if measure is None:
            raise InvalidToolArguments(f"unknown measure '{criterion.measure}': list_school_measures has the ids")
        if measure.id in seen:
            raise InvalidToolArguments(f"'{measure.id}' is named twice")
        seen.add(measure.id)
        direction = criterion.direction or measure.default_direction
        if direction not in ("higher", "lower"):
            raise InvalidToolArguments("direction must be 'higher' or 'lower'")
        if criterion.must_min is not None and criterion.must_max is not None and criterion.must_min > criterion.must_max:
            raise InvalidToolArguments("must_min cannot be above must_max")
        criteria.append({"measure": measure, "weight": criterion.weight, "direction": direction,
                         "must_min": criterion.must_min, "must_max": criterion.must_max,
                         "withheld": measure.pupil_mix and not pupil_mix_ranked()})
    return {"criteria": criteria, "pool": args.pool, "area_id": args.area_id, "lat": args.lat, "lng": args.lng, "radius_km": args.radius_km,
            "council": (args.council or "").strip(), "region": args.region, "phase": args.phase,
            "filter": args.filter, "min_cohort": args.min_cohort, "limit": args.limit}


# --- The scorer: pure, so the web and MCP orders are one by construction ---------------------------------------

def percentiles(values: Mapping[str, float], direction: str) -> dict[str, float]:
    """0-100 per school, direction-aware: the best scores 100 and ties share the best percentile of their group."""
    n = len(values)
    ordered = sorted(values.items(), key=lambda item: item[1], reverse=(direction == "higher"))
    out: dict[str, float] = {}
    first, previous = 0, None
    for index, (urn, value) in enumerate(ordered):
        if value != previous:
            first, previous = index, value
        out[urn] = 100.0 * (n - first) / n
    return out


def _usable(entry: Mapping[str, Any] | None, min_cohort: int) -> float | None:
    """A value the ranking can use: present, and from a cohort of min_cohort or more where a cohort is published."""
    if not entry or entry.get("value") is None:
        return None
    cohort = entry.get("cohortSize")
    return None if cohort is not None and entry.get("cohortCounts", True) and cohort < min_cohort else entry["value"]


def _must_reason(criterion: Mapping[str, Any], value: float | None) -> str | None:
    low, high, label = criterion["must_min"], criterion["must_max"], criterion["measure"].label
    if low is None and high is None:
        return None
    if value is None:
        return f"{label}: no published value"
    if low is not None and value < low:
        return f"{label} {value:g} is below the minimum {low:g}"
    if high is not None and value > high:
        return f"{label} {value:g} is above the maximum {high:g}"
    return None


def score_schools(scored: Mapping[str, Mapping[str, Any]], criteria: list[dict], min_cohort: int
                  ) -> tuple[list[dict], dict[str, str], list[str]]:
    """Rank `scored` (urn -> {"name", "values": {measure_id: {"value", "year", "cohortSize", "sourceRelease"}}}).

    Returns (ranked schools best first, ties sharing the best rank; excluded urn -> reason; unscored urns).
    Each ranked school carries per-criterion parts (value, year, percentile, weight) and its missing list."""
    active = [c for c in criteria if not c["withheld"]]
    excluded: dict[str, str] = {}
    for urn, school in scored.items():
        for criterion in active:
            reason = _must_reason(criterion, _usable(school["values"].get(criterion["measure"].id), min_cohort))
            if reason:
                excluded[urn] = reason
                break
    kept = {urn: school for urn, school in scored.items() if urn not in excluded}
    ranks = {c["measure"].id: percentiles(
        {urn: value for urn, school in kept.items()
         if (value := _usable(school["values"].get(c["measure"].id), min_cohort)) is not None}, c["direction"])
        for c in active}
    ranked, unscored = [], []
    for urn, school in kept.items():
        parts, missing = [], []
        for criterion in active:
            measure_id = criterion["measure"].id
            percentile = ranks[measure_id].get(urn)
            if percentile is None:
                missing.append(measure_id)
                continue
            entry = school["values"][measure_id]
            parts.append({"measure": measure_id, "value": entry["value"], "year": entry.get("year"),
                          "cohortSize": entry.get("cohortSize"), "sourceRelease": entry.get("sourceRelease"),
                          "percentile": round(percentile, 1), "weight": criterion["weight"]})
        weights = sum(part["weight"] for part in parts)
        if not parts or weights < MIN_COVERAGE * sum(c["weight"] for c in active):
            unscored.append(urn)
            continue
        score = sum(part["weight"] * part["percentile"] for part in parts) / weights
        total = sum(c["weight"] for c in active)
        ranked.append({"urn": urn, "name": school["name"], "phase": school.get("phase"),
                       "selective": bool(school.get("selective")), "score": round(score, 1), "coverage": round(weights / total, 2), "parts": parts,
                       "missing": missing})
    ranked.sort(key=lambda row: (-row["score"], -row["coverage"], row["name"], row["urn"]))
    rank, last = 0, None
    for index, row in enumerate(ranked):
        if (row["score"], row["coverage"]) != last:
            rank, last = index + 1, (row["score"], row["coverage"])
        row["rank"] = rank
    return ranked, excluded, unscored


def trend_slope(points: list[float]) -> float:
    """Least-squares slope of equally spaced points (per year)."""
    n = len(points)
    mean_x, mean_y = (n - 1) / 2, sum(points) / n
    spread = sum((x - mean_x) ** 2 for x in range(n))
    return sum((x - mean_x) * (y - mean_y) for x, y in enumerate(points)) / spread if spread else 0.0


# --- Loading the pool and its values ---------------------------------------------------------------------------

ACTIVE_O = "o." + schools.IN_ACTIVE_RELEASE

POOL_CONDITIONS = {
    "near": ("ST_DWithin({a}.location::geography, ST_MakePoint(%(lng)s, %(lat)s)::geography, %(metres)s)"),
    "region": "{a}.region_code = %(region)s",
    "england": "TRUE",
}
# A council matches by its key (council_key): GIAS and the ONS name a few inverted ("Kingston upon Hull, City of",
# "Bristol, City of") where DfE's tables say "Kingston upon Hull", so the stored name is keyed the same way.
_COUNCIL_KEY_SQL = "regexp_replace(lower(btrim({column})), ', (city|county) of$', '') = %(council)s"
COUNCIL_CONDITION = {"s": _COUNCIL_KEY_SQL.format(column="s.attributes ->> 'localAuthority'"),
                     "i": _COUNCIL_KEY_SQL.format(column="i.local_authority")}
_INVERTED_COUNCIL = re.compile(r", (city|county) of$")


def council_key(name: str) -> str:
    """A council's name as the pool matches it: lower case, single spaces, no inverted ', City of' / ', County of'."""
    return _INVERTED_COUNCIL.sub("", " ".join(name.lower().split()))


def _pool_urns(connection: Any, request: Mapping[str, Any]) -> tuple[set[str], set[str]]:
    """(state URNs, independent URNs) in the pool, inside the call's scope."""
    params = {"lat": request["lat"], "lng": request["lng"], "metres": request["radius_km"] * 1000,
              "region": request["region"], "council": council_key(request["council"] or "")}

    def condition(alias: str) -> str:
        if request["pool"] == "council":
            return COUNCIL_CONDITION[alias]
        return POOL_CONDITIONS[request["pool"]].format(a=alias)

    state = {row["urn"] for row in connection.execute(schools.scoped(
        f"""-- school-rank:pool
SELECT s.urn FROM school s
WHERE s.location IS NOT NULL AND s.successor_urn IS NULL AND {condition('s')} AND {schools.scope('s')}"""), params)}
    independent: set[str] = set()
    if list(connection.execute(schools.INDEPENDENT_TABLE_SQL))[0]["t"]:
        independent = {row["urn"] for row in connection.execute(schools.scoped(
            f"""-- school-rank:pool-independent
SELECT i.urn FROM independent_school i WHERE i.{schools.IN_ACTIVE_RELEASE} AND {condition('i')} AND {schools.scope('i')}"""),
            params)}
    return state, independent


def _entry(value: Any, year: Any, cohort: Any, release: Any, cohort_counts: bool = True) -> dict:
    return {"value": round(float(value), 2), "year": None if year is None else str(year),
            "cohortSize": cohort, "sourceRelease": release, "cohortCounts": cohort_counts}


NUMBER_O = ("NOT coalesce((o.value ->> 'suppressed')::boolean, false) "
            "AND jsonb_typeof(o.value -> 'value') = 'number'")


def _observations(connection: Any, measure: RankableMeasure, urns: list[str]) -> dict[str, dict]:
    rows = connection.execute(f"""-- school-rank:observation
SELECT o.urn, (o.value ->> 'value')::float8 AS value, o.cohort_size, o.academic_year, o.source_release_id
FROM school_observation o
WHERE o.observation_kind = %(kind)s AND o.urn = ANY(%(urns)s) AND {ACTIVE_O} AND {NUMBER_O}
  AND o.academic_year = (SELECT max(o.academic_year) FROM school_observation o
                         WHERE o.observation_kind = %(kind)s AND {ACTIVE_O} AND {NUMBER_O})""",
                              {"kind": measure.id, "urns": urns})
    return {row["urn"]: _entry(row["value"], row["academic_year"], row["cohort_size"], row["source_release_id"])
            for row in rows}


def _trends(connection: Any, measure: RankableMeasure, urns: list[str]) -> dict[str, dict]:
    """The slope over each school's latest TREND_YEARS years, when the newest of them is the measure's latest year;
    every year must meet the cohort minimum (checked by the caller through the smallest cohort)."""
    base = measure.id.removeprefix("trend-")
    rows = connection.execute(f"""-- school-rank:trend
SELECT o.urn, o.academic_year, (o.value ->> 'value')::float8 AS value, o.cohort_size, o.source_release_id
FROM school_observation o
WHERE o.observation_kind = %(kind)s AND o.urn = ANY(%(urns)s) AND {ACTIVE_O} AND {NUMBER_O}
ORDER BY o.urn, o.academic_year""", {"kind": base, "urns": urns})
    series: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        series.setdefault(row["urn"], []).append(row)
    latest = max((points[-1]["academic_year"] for points in series.values()), default=None)
    out = {}
    for urn, points in series.items():
        points = points[-TREND_YEARS:]
        if len(points) < TREND_YEARS or points[-1]["academic_year"] != latest:
            continue
        cohorts = [p["cohort_size"] for p in points if p["cohort_size"] is not None]
        out[urn] = _entry(trend_slope([p["value"] for p in points]),
                          f"{points[0]['academic_year']} to {points[-1]['academic_year']}",
                          min(cohorts) if cohorts else None, points[-1]["source_release_id"])
    return out


REPORT_CARD_ORDER = {"Exceptional": 5, "Strong standard": 4, "Expected standard": 3, "Needs attention": 2,
                     "Urgent improvement": 1}


def _ofsted(connection: Any, measure: RankableMeasure, urns: list[str]) -> dict[str, dict]:
    if measure.id == "ofsted-legacy-overall":
        rows = connection.execute(f"""-- school-rank:ofsted-legacy
SELECT * FROM ({schools.STANDING_INSPECTION_CTE}) AS standing WHERE urn = ANY(%(urns)s)""", {"urns": urns})
        return {row["urn"]: _entry(5 - row["standing_overall"], (row["standing_date"] or "")[:4] or None, None,
                                   row["standing_release"])
                for row in rows
                if not (row["standing_framework"] or "").startswith("report-card")
                and row["standing_overall"] in (1, 2, 3, 4)}
    rows = connection.execute(f"""-- school-rank:ofsted-report-card
SELECT DISTINCT ON (o.urn) o.urn, o.judgements, o.start_date::text AS start_date, o.source_release_id
FROM school_inspection o
WHERE o.urn = ANY(%(urns)s) AND {ACTIVE_O} AND starts_with(o.framework, 'report-card')
ORDER BY o.urn, o.start_date DESC NULLS LAST, o.inspection_number DESC""", {"urns": urns})
    out = {}
    for row in rows:
        grades = [REPORT_CARD_ORDER[g] for g in (row["judgements"] or {}).values() if g in REPORT_CARD_ORDER]
        if grades:
            out[row["urn"]] = _entry(min(grades), (row["start_date"] or "")[:4] or None, None, row["source_release_id"])
    return out


def _parent_view(connection: Any, measure: RankableMeasure, urns: list[str]) -> dict[str, dict]:
    from . import school_card

    rows = connection.execute(f"""-- school-rank:parent-view
SELECT DISTINCT ON (o.urn) o.urn, o.survey, o.period_start::text AS period_start, o.as_at::text AS as_at,
  o.submissions, o.response_rate, o.answers, o.source_release_id
FROM school_parent_view o WHERE o.urn = ANY(%(urns)s) AND {ACTIVE_O}
ORDER BY o.urn, o.as_at DESC NULLS LAST""", {"urns": urns})
    key = "happyPercent" if measure.id == "parent-view-happy" else "recommendPercent"
    out = {}
    for row in rows:
        view = school_card.parent_view(row)
        if view and view.get(key) is not None:
            # Ofsted publishes from 10 responses; the results cohort minimum does not apply to them.
            out[row["urn"]] = _entry(view[key], view["period"], view["responses"], row["source_release_id"],
                                     cohort_counts=False)
    return out


def _admissions(connection: Any, measure: RankableMeasure, urns: list[str]) -> dict[str, dict]:
    rows = connection.execute(f"""-- school-rank:admissions
SELECT DISTINCT ON (o.urn) o.urn, o.first_preferences, o.first_preference_offers, o.entry_year, o.source_release_id
FROM school_admission_demand o
WHERE o.urn = ANY(%(urns)s) AND {ACTIVE_O} AND o.first_preferences > 0 AND o.first_preference_offers IS NOT NULL
ORDER BY o.urn, o.entry_year DESC, o.entry_point""", {"urns": urns})
    return {row["urn"]: _entry(100 * (1 - row["first_preference_offers"] / row["first_preferences"]), row["entry_year"],
                               row["first_preferences"], row["source_release_id"], cohort_counts=False)
            for row in rows}


WORKFORCE_COLUMNS = {"workforce-pupils-per-teacher": "pupils_per_teacher",
                     "workforce-pupils-per-adult": "pupils_per_adult"}
FINANCE_COLUMNS = {"finance-income-per-pupil": "total_income", "finance-spend-per-pupil": "total_expenditure",
                   "finance-reserve-per-pupil": "revenue_reserve"}


def _workforce(connection: Any, measure: RankableMeasure, urns: list[str]) -> dict[str, dict]:
    column = WORKFORCE_COLUMNS[measure.id]
    rows = connection.execute(f"""-- school-rank:workforce
SELECT DISTINCT ON (o.urn) o.urn, o.{column} AS value, o.academic_year, o.source_release_id
FROM school_workforce o WHERE o.urn = ANY(%(urns)s) AND {ACTIVE_O} AND o.{column} IS NOT NULL
ORDER BY o.urn, o.academic_year DESC""", {"urns": urns})
    return {row["urn"]: _entry(row["value"], row["academic_year"], None, row["source_release_id"]) for row in rows}


def _finance(connection: Any, measure: RankableMeasure, urns: list[str]) -> dict[str, dict]:
    column = FINANCE_COLUMNS[measure.id]
    rows = connection.execute(f"""-- school-rank:finance
SELECT DISTINCT ON (o.urn) o.urn, (o.{column} / o.pupils_fte)::float8 AS value, o.period, o.source_release_id
FROM school_finance o WHERE o.urn = ANY(%(urns)s) AND {ACTIVE_O} AND o.pupils_fte > 0 AND o.{column} IS NOT NULL
ORDER BY o.urn, o.period DESC""", {"urns": urns})
    return {row["urn"]: _entry(row["value"], row["period"], None, row["source_release_id"]) for row in rows}


def _capacity(connection: Any, measure: RankableMeasure, urns: list[str]) -> dict[str, dict]:
    rows = connection.execute(f"""-- school-rank:capacity
SELECT o.urn, (100.0 * o.pupils / o.capacity)::float8 AS value, o.census_date::text AS census_date, o.source_release_id
FROM school_profile o WHERE o.urn = ANY(%(urns)s) AND {ACTIVE_O} AND o.capacity > 0 AND o.pupils IS NOT NULL""",
                              {"urns": urns})
    return {row["urn"]: _entry(row["value"], (row["census_date"] or "")[:4] or None, None, row["source_release_id"])
            for row in rows}


LOADERS: dict[str, Callable[[Any, RankableMeasure, list[str]], dict[str, dict]]] = {
    "observation": _observations, "trend": _trends, "ofsted": _ofsted, "parent-view": _parent_view,
    "admissions": _admissions, "workforce": _workforce, "finance": _finance, "capacity": _capacity,
}


def measure_values(connection: Any, measure_ids: list[str], urns: list[str]) -> tuple[dict[str, dict], list[str]]:
    """Each school's figure for each measure, as the ranking reads it (urn -> measure id -> entry), for showing beside a
    ranking; the pupil-mix measures stay unread while PUPIL_MIX_FLAG is off and are returned as withheld."""
    values: dict[str, dict] = {}
    withheld = []
    for measure_id in measure_ids:
        measure = BY_ID[measure_id]
        if measure.pupil_mix and not pupil_mix_ranked():
            withheld.append(measure_id)
            continue
        if not urns:
            continue
        for urn, entry in LOADERS[measure.kind](connection, measure, urns).items():
            values.setdefault(urn, {})[measure_id] = entry
    return values, withheld


def _pool_label(request: Mapping[str, Any]) -> str:
    pool = request["pool"]
    if pool == "near":
        return f"Within {request['radius_km']:g} km"
    if pool == "council":
        return request["council"]
    if pool == "region":
        return coverage.REGIONS[request["region"]]
    return "England"


def rank(connection: Any, request: Mapping[str, Any], release_id: str,
         points: Callable[[], list[Mapping[str, Any]]]) -> dict:
    """school-rank.v1 for a validated request; `points` gives the map's school points (school-points.v1)."""
    from . import school_filter

    criteria = request["criteria"]
    origin = _origin(connection, request, release_id)
    if origin is not None and request["pool"] == "near" and request["lat"] is None:
        # area_point reads every LSOA, so the scope check validate_rank_request gives a point is made here.
        served = current_scope()
        if not served.contains(origin["lat"], origin["lon"]):
            raise InvalidToolArguments(f"that area is outside {served.covers}")
        request = {**request, "lat": origin["lat"], "lng": origin["lon"]}
    state_urns, independent_urns = _pool_urns(connection, request)
    keep = school_filter.parse(request["filter"])
    phase = request["phase"]
    kept = [point for point in points()
            if (point["urn"] in state_urns if point.get("kind") != "independent" else point["urn"] in independent_urns)
            and school_filter.matches(point, keep) and (phase == "all" or point.get("phase") == phase)]
    state = {point["urn"]: {"name": point["name"], "phase": point.get("phase"),
                            "selective": bool(point.get("selective")), "values": {}}
             for point in kept if point.get("kind") != "independent"}
    independent = sorted((point for point in kept if point.get("kind") == "independent"),
                         key=lambda point: point["name"])
    urns = sorted(state)
    for criterion in criteria:
        if criterion["withheld"] or not urns:
            continue
        measure = criterion["measure"]
        for urn, entry in LOADERS[measure.kind](connection, measure, urns).items():
            if urn in state:
                state[urn]["values"][measure.id] = entry
    ranked, excluded, unscored = score_schools(state, criteria, request["min_cohort"])
    withheld = [c["measure"].id for c in criteria if c["withheld"]]
    warnings = []
    if request["pool"] == "council" and not state_urns and not independent_urns:
        warnings.append(f"No school lists its local authority as '{request['council']}': check the name "
                        "(search_places gives the council's own name), or use the near or region pool.")
    if request["min_cohort"] < DEFAULT_MIN_COHORT:
        warnings.append(f"Cohort minimum {request['min_cohort']} is below {DEFAULT_MIN_COHORT}: small cohorts swing "
                        "widely from year to year.")
    if withheld:
        warnings.append(f"Not ranked: {', '.join(BY_ID[m].label for m in withheld)}. Pupil-mix measures describe "
                        f"who a school serves and stay descriptive while {PUPIL_MIX_FLAG} is off.")
    shown = ranked[:request["limit"]]
    # Round 3 m16: each grade with its date, framework and Ofsted page on the row itself (no inspection row: no grade
    # claimed), the newer ungraded visit's date beside it, and the DfE page the measures come from.
    standing = schools.standing_inspections(connection, [row["urn"] for row in shown])
    for row in shown:
        row.update(verify_links.school_urls(row["urn"]))
        inspection = standing.get(row["urn"])
        if inspection:
            row.update({key: inspection.get(name) for key, name in INSPECTION_FIELDS
                        if inspection.get(name) is not None or name == "grade"})
    listed_independent = [{"urn": p["urn"], "name": p["name"], "stage": p.get("stage"),
                           "aLevelRank": p.get("aLevelRank")} for p in independent[:LISTED_INDEPENDENT]]
    if origin is not None:
        where = {point["urn"]: point for point in kept}
        for row in shown + listed_independent:
            row["metres"] = _metres(origin, where[row["urn"]])
    selective = [row["name"] for row in shown if row["selective"]]
    if selective:
        warnings.append(f"Selective (grammar) schools: {', '.join(selective[:5])}"
                        f"{f' and {len(selective) - 5} more' if len(selective) > 5 else ''}. They admit by entrance "
                        "exam, so their results partly reflect who they admit, and living nearby gives no place.")
    releases = sorted({part["sourceRelease"] for row in ranked for part in row["parts"] if part["sourceRelease"]})
    return {
        "schemaVersion": SCHEMA_VERSION,
        "productReleaseId": release_id,
        "pool": {"kind": request["pool"], "label": _pool_label(request), "region": request["region"]
                 if request["pool"] == "region" else None, "council": request["council"] or None,
                 "areaId": request.get("area_id"), "lat": request["lat"], "lng": request["lng"],
                 "radiusKm": request["radius_km"] if request["pool"] == "near" else None,
                 "stateSchools": len(state), "independentSchools": len(independent)},
        "phase": phase,
        "filter": school_filter.text(keep),
        "minCohort": request["min_cohort"],
        "criteria": [{"measure": c["measure"].id, "label": c["measure"].label, "unit": c["measure"].unit,
                      "weight": c["weight"], "direction": c["direction"], "mustMin": c["must_min"],
                      "mustMax": c["must_max"], "withheld": c["withheld"], "pupilMix": c["measure"].pupil_mix,
                      "description": c["measure"].description} for c in criteria],
        "rankedCount": len(ranked),
        "schools": shown,
        "unscoredCount": len(unscored),
        "excludedCount": len(excluded),
        "excluded": [{"urn": urn, "name": state[urn]["name"], "reason": reason}
                     for urn, reason in sorted(excluded.items(), key=lambda item: state[item[0]]["name"])
                     ][:LISTED_EXCLUDED],
        "independent": listed_independent,
        "withheld": [] if pupil_mix_ranked() else ["pupilMixRanked"],
        "withheldCriteria": withheld,
        "warnings": warnings,
        "sources": releases,
        "caveats": [NO_PLACE_WORDING, RELATIVE_WORDING,
                    "Independent schools are listed apart and never ranked with state schools."]
                   + ([DISTANCE_CAVEAT] if origin is not None else []),
    }


def _origin(connection: Any, request: Mapping[str, Any], release_id: str) -> Mapping[str, Any] | None:
    """The area_id's point row (lat, lon), or None without one; an unknown area is the caller's error."""
    if not request.get("area_id"):
        return None
    from . import personal_places

    point = personal_places.area_point(connection, release_id, request["area_id"])
    if point is None:
        raise InvalidToolArguments(f"unknown area_id '{request['area_id']}': use an LSOA id from find_areas")
    return point


def _metres(origin: Mapping[str, Any], point: Mapping[str, Any]) -> int | None:
    """Straight-line metres from the area's point to a school point, to the nearest 10 m."""
    from . import personal_places

    if point.get("latitude") is None or point.get("longitude") is None:
        return None
    km = personal_places.haversine_km(float(origin["lat"]), float(origin["lon"]),
                                      float(point["latitude"]), float(point["longitude"]))
    return int(round(km * 1000, -1))


# --- MCP tools ---------------------------------------------------------------------------------------------------

def _rank_schools(context: ToolContext, args: RankSchoolsInput) -> dict:
    payload = context.reader.rank_schools(args.model_dump(exclude_none=True), cancel=context.cancel)
    return envelope.wrap(payload, schema_version="tool-rank-schools.v1", release_id=payload["productReleaseId"],
                         confidence="high" if payload["schools"] else "none",
                         sources=[{"release": release} for release in payload["sources"]],
                         caveats=payload["caveats"] + payload["warnings"])


class ListSchoolMeasuresInput(StrictInput):
    pass


def _list_school_measures(context: ToolContext, _: ListSchoolMeasuresInput) -> dict:
    payload = list_measures()
    return envelope.wrap(payload["measures"], schema_version="tool-list-school-measures.v1", release_id="catalogue",
                         confidence="high",
                         caveats=[f"Pupil-mix measures are descriptive only while {PUPIL_MIX_FLAG} is off."]
                         if payload["withheld"] else [])


TOOLS = [
    ToolSpec("rank_schools",
             "Rank schools against the user's weighted criteria (1-8: any school measure from list_school_measures, "
             "weight 1-5, higher or lower is better, optional must range) within a pool (near a point, one "
             "council, one region, or England) and the map's Schools filter (phase, Ofsted, type, intake, faith). "
             "Returns each school's score (weighted mean of its percentiles in the pool), rank and per-criterion "
             "value with year and source; a missing value is listed, never a zero. With area_id (an LSOA from find_areas) "
             "each school also carries straight-line metres from that neighbourhood. Independent schools are a "
             "separate unranked list. Pupil-mix measures score nothing while CLOSE_KNIT_SCHOOL_PUPIL_MIX_RANKED is "
             "off. A ranking never promises a school place.",
             RankSchoolsInput, _rank_schools, "tool-rank-schools.v1", ("schools",)),
    ToolSpec("list_school_measures",
             "The rankable school measures for rank_schools: id, label, unit, default direction, and whether it is "
             "a pupil-mix measure that cannot be ranked now.",
             ListSchoolMeasuresInput, _list_school_measures, "tool-list-school-measures.v1", ("schools",)),
]

