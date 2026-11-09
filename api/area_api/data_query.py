"""query (docs/architecture/mcp-data-api.md §7): many areas or schools at once, in a JSON grammar, never raw SQL.

    query(context, QueryInput)   the tool function W3 registers; DataError for every refusal in §2

Areas: filters by value, percentile in scope, vs a reference, change over N years, places inside or near, inside
other areas, a custom preset; rows at a level (lsoa, msoa, lad, rgn), as groups with stats above the metrics'
carrier; sort by a metric, a group stat, the deviation from the scope's median or a standing; pages with `next` and
a CSV link. Schools: data_query_schools. Named queries: data_saved.

A group's metric key is its own figure (stat "value"): the publisher's for the whole council or region where one is
published (method "official"), else the weighted mean of all its rows (method "weighted mean of N LSOAs"), each row
weighed by the metric's denominator (premises, residents) or its dwellings (data_query_sql.OFFICIAL, weight_of).
Stats of the rows passing the filters (median, p25...) keep their own keys, "<metric>.median".

The order of work is the design's: validate (pydantic, then every metric against the served catalogue: flags hide
metrics there, so a withheld metric is unknown here as on the site), guard (people, coverage, level), build
(data_query_sql), run read-only under the 8 s timeout. Answers are cached per release and query for 600 s.
"""
from __future__ import annotations

import copy
import difflib
import json
import threading
import time
from typing import Any, Literal, Mapping

from pydantic import Field, ValidationError

from . import (coverage, custom_criteria, data_catalogue, data_csv, data_ids, data_places, data_query_schools,
               data_saved, evidence, feature_flags, kinds, layers, regions, repository, safety, scope, share_links)
from .data_envelope import DataError, compact, rating, size, wrap
from .data_ids import Named
from .data_query_sql import CARRIERS, LEVELS, MAX_PLACE_CANDIDATES, STATS, Change, Col, Places, Plan
from .data_query_sql import begin_read_only, compile_plan, official_of, run, weight_of
from .toolspec import InvalidToolArguments, StrictInput, ToolContext

SCHEMA_VERSION = "tool-query.v1"
BUDGET = 12_000
MAX_PAGE_SIZE = 50
COVERED = 0.9  # a metric's share of the scope's areas with a value, below which the scope is refused
CACHE_SECONDS, CACHE_ENTRIES = 600, 256
NATION = "uk:nation:E92000001"
# With CLOSE_KNIT_CENSUS_RANKED on, Census ranks as /layers does, but these tables stay out of query until the
# planned CLOSE_KNIT_PEOPLE_CRITERIA exists (§12).
PEOPLE_TABLES = ("ethnic", "religion", "language", "birth", "identity", "passport")
VALID = "describe_data(kind: 'area') lists every metric"

_cache: dict[tuple, tuple[float, dict]] = {}
_cache_lock = threading.Lock()


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


class QueryInput(StrictInput):
    kind: Literal["area", "school"] = Field(default="area", description="[option] What the rows are.")
    level: Literal["lsoa", "msoa", "lad", "borough", "rgn"] | None = Field(default=None, description=(
        "[option] Row level. Above the metrics' carrier, rows are groups: each metric is the group's own figure (official, "
        "else the weighted mean of all its rows; defs and items[].method say which), with fit counts, the best row "
        "and stats of the passing rows when asked."))
    scope: str | list[str] | None = Field(default=None, description=(
        "[scope] england | london | a region name | a typed area id | a list of up to 10 ids. Where rows come from, the "
        "reference and the ranking population. Default: what the service covers."))
    fields: list[str | dict] | None = Field(default=None, max_length=12, description=(
        "[select fields] Facts per row: metric ids, or group stats {stat, metric}. Default: the filter and sort metrics."))
    filters: list[dict] | None = Field(default=None, max_length=12, description=(
        "[filter: range] Row conditions, ANDed: {metric, min?, max?} | {metric, pct_min?, pct_max?} | {metric, vs: above|below, "
        "ref?: scope|london|england, by?} | {metric, change: {years, min?, max?, unit?: abs|pct}} | "
        "{places: {category?, brand?, min?, max?, within_m?}} | {in: [ids]} | {not_in: [ids]} | {custom, min?, max?}. "
        "Schools: {phase} | {ofsted: [grades]} | {measure, min?, max?} | {near, within_m?}."))
    group_filters: list[dict] | None = Field(default=None, max_length=6, description=(
        "[filter: range] Group conditions (HAVING): {stat: value|median|mean|p25|p75|best10|count|fit_share, metric?, min?, max?}; "
        "value is the group's own figure."))
    sort: dict | None = Field(default=None, description=(
        "[sort] {metric, dir?} | {stat, metric, dir?} | {deviation: metric, dir?} | {standing: [metrics], dir?}. Default: "
        "the first filter's metric, better end first. One key: a list sorts by its first entry, the rest named in caveats."))
    page: int = Field(default=1, ge=1, le=4000, description="[paging] Page; next gives the following one.")
    page_size: int = Field(default=10, ge=1, description="[paging] Rows per page, at most 50 (limit reads as page_size).")
    standouts: bool | None = Field(default=None, description="[option] Groups: up to 3 best rows from groups not on the page.")
    saved: str | None = Field(default=None, max_length=80, description=(
        "[id] A named query: metric:<id>, custom:<preset>, lens:<preset>, school:<axis>; the other params refine it."))
    period: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$", description="[filter: exact] YYYY-MM; default each metric's latest.")
    release: str | None = Field(default=None, max_length=80, description="[paging] From next.release: a caveat says if rows moved between pages.")


# --- the grammar ------------------------------------------------------------------------------------------------

class _Value(StrictInput):
    metric: str = Field(max_length=80)
    min: float | None = None
    max: float | None = None


class _Pct(StrictInput):
    metric: str = Field(max_length=80)
    pct_min: float | None = Field(default=None, ge=0, le=100)
    pct_max: float | None = Field(default=None, ge=0, le=100)


class _Vs(StrictInput):
    metric: str = Field(max_length=80)
    vs: Literal["above", "below"]
    ref: Literal["scope", "london", "england"] = "scope"
    by: float | None = Field(default=None, ge=0)


class _ChangeSpec(StrictInput):
    years: int = Field(ge=1, le=10)
    min: float | None = None
    max: float | None = None
    unit: Literal["abs", "pct"] = "abs"


class _Change(StrictInput):
    metric: str = Field(max_length=80)
    change: _ChangeSpec


class _PlaceSpec(StrictInput):
    category: str | None = Field(default=None, max_length=60)
    brand: str | None = Field(default=None, max_length=60)
    min: int | None = Field(default=None, ge=0)
    max: int | None = Field(default=None, ge=0)
    within_m: int | None = Field(default=None, ge=100, le=3000)


class _Places(StrictInput):
    places: _PlaceSpec


class _In(StrictInput):
    in_: list[str] = Field(alias="in", min_length=1, max_length=10)


class _NotIn(StrictInput):
    not_in: list[str] = Field(min_length=1, max_length=10)


class _Custom(StrictInput):
    custom: str = Field(max_length=40)
    min: float | None = None
    max: float | None = None


class _GroupFilter(StrictInput):
    stat: Literal[STATS]  # type: ignore[valid-type]
    metric: str | None = Field(default=None, max_length=80)
    min: float | None = None
    max: float | None = None


class _Stat(StrictInput):
    stat: Literal[STATS]  # type: ignore[valid-type]
    metric: str | None = Field(default=None, max_length=80)


class _Sort(StrictInput):
    metric: str | None = Field(default=None, max_length=80)
    stat: Literal[STATS] | None = None  # type: ignore[valid-type]
    deviation: str | None = Field(default=None, max_length=80)
    standing: list[str] | None = Field(default=None, min_length=1, max_length=6)
    dir: Literal["asc", "desc"] | None = None


def _model(model: type[StrictInput], raw: Any, what: str) -> Any:
    try:
        return model.model_validate(raw)
    except ValidationError as error:
        first = error.errors()[0]
        raise InvalidToolArguments(f"{what} {json.dumps(raw)[:120]}: "
                                   f"{'.'.join(str(p) for p in first['loc']) or 'value'}: {first['msg']}") from error


def _filter_model(raw: Any) -> Any:
    if not isinstance(raw, dict):
        raise InvalidToolArguments(f"a filter is an object, not {json.dumps(raw)[:60]}")
    for key, model in (("places", _Places), ("in", _In), ("not_in", _NotIn), ("custom", _Custom),
                       ("change", _Change), ("vs", _Vs)):
        if key in raw:
            return _model(model, raw, "filter")
    if "pct_min" in raw or "pct_max" in raw:
        return _model(_Pct, raw, "filter")
    value = _model(_Value, raw, "filter")
    if value.min is None and value.max is None:
        raise InvalidToolArguments(f"filter {json.dumps(raw)[:80]}: a value filter needs min or max")
    return value


# --- metrics, scope and guards ----------------------------------------------------------------------------------

def better_end(entry: Mapping[str, Any]) -> str | None:
    """higher | lower | None (neutral: dearer or busier is not worse), as the site's layers read it (layers.layer:
    LOWER_IS_BETTER wins over the direction)."""
    if entry["id"] in layers.LOWER_IS_BETTER:
        return "lower"
    return "higher" if entry.get("direction") == "higher-is-better" else None


# Group stats that summarise one metric's values; count and fit_share count rows and need none.
METRIC_STATS = ("value", "median", "mean", "p25", "p75", "best10")


def _stat_col(resolve: "_Resolver", stat: str, metric_id: str | None, level: str | None) -> int | None:
    if metric_id is None:
        if stat in METRIC_STATS:
            raise InvalidToolArguments(f"stat {stat} needs a metric: {{stat: '{stat}', metric: <id>}}")
        return None
    return resolve.col(metric_id, level)


# Metrics whose missing figures have a reason (crime_gap, migration 151): a force that did not publish.
GAP_METRICS = ("crime",)
GAP_REASON = "force did not publish"


def _gap_kinds(metric_id: str) -> tuple[str, ...] | None:
    """The figures that may stand in for a missing one of this metric, as its flags serve them; None: no gaps."""
    if metric_id not in GAP_METRICS:
        return None
    return tuple(kind for kind, on in (("estimate", feature_flags.crime_partial_year),
                                       ("last-known", feature_flags.crime_last_known)) if on())


def _people(metric_id: str, entry: Mapping[str, Any] | None) -> bool:
    if not (evidence.is_never_ranked(metric_id) or (entry or {}).get("descriptiveOnly")):
        return False
    return not feature_flags.census_ranked() or any(word in metric_id for word in PEOPLE_TABLES)


def _shift(period: str, years: int) -> str:
    return f"{int(period[:4]) - years:04d}{period[4:]}"


def read_level(entry: Mapping[str, Any], level: str | None) -> str:
    """The kind a metric is read at: the level asked when the metric holds its own rows there (storedLevels, as
    crime's LADs: offences over residents), else its carrier, whose rows a coarser level groups (a median)."""
    carrier, level = kinds.normalise(entry["carrier"]), kinds.normalise(level)
    if (level in CARRIERS and level in (entry.get("storedLevels") or ())
            and CARRIERS.index(level) > CARRIERS.index(carrier)):
        return level
    return carrier


class _Resolver:
    """Metric ids to plan columns, once each; the catalogue entry beside each for defs, coverage and sources."""

    def __init__(self, context: ToolContext, catalogue: Mapping[str, Any], period: str | None):
        self.context, self.period = context, period
        self.by_id = {entry["id"]: entry for entry in catalogue["metrics"]}
        self.cols: list[Col] = []
        self.entries: list[dict] = []
        self.changes: list[Change] = []

    def col(self, metric_id: str, level: str | None = None) -> int:
        for index, col in enumerate(self.cols):
            if col.id == metric_id:
                return index
        kind, _, key = metric_id.partition(":")
        if kind in ("custom", "lens") and key:
            col, entry = self._pseudo(kind, key, metric_id, level)
        else:
            entry = self.by_id.get(metric_id)
            if _people(metric_id, entry):
                raise DataError("people", metric=metric_id, hint="Census figures describe who lives in an area: "
                                "get([id]) reads one area's, they are never filtered, sorted or listed")
            if entry is None:
                raise DataError("unknown-field", field=metric_id, valid=VALID,
                                didYouMean=difflib.get_close_matches(metric_id, sorted(self.by_id), n=3))
            period = self.period or entry.get("defaultPeriod")
            if self.period and self.period not in entry.get("periods", ()):
                raise DataError("no-period", metric=metric_id, periods=entry.get("periods", [])[-6:])
            col = Col(metric_id, read_level(entry, level), period, better_end(entry), gaps=_gap_kinds(metric_id))
        self.cols.append(col)
        self.entries.append(entry)
        return len(self.cols) - 1

    def _pseudo(self, kind: str, key: str, metric_id: str, level: str | None) -> tuple[Col, dict]:
        if kind == "custom":
            if custom_criteria.preset_criterion(key) is None:
                raise _unknown_preset(metric_id)
            pack = self.context.reader.preset_pack(key, repository.area_titles, cancel=self.context.cancel)
            carrier = "lsoa"
        else:
            if key not in custom_criteria.LENS_PRESETS:
                raise _unknown_preset(metric_id)
            carrier = level if level in custom_criteria.LENS_CARRIERS else "msoa"
            with self.context.reader._connect() as connection:
                pack = custom_criteria.lens_pack(connection, key, carrier)
        values = [(row["geographyId"], row["value"]) for row in pack.get("values") or ()]
        entry = {"id": metric_id, "label": pack.get("criterion", {}).get("label") or key, "unit": pack.get("unit"),
                 "carrier": carrier, "src": custom_criteria.OSM_SOURCE}
        col = Col(metric_id, carrier, None, "higher", values=(tuple(i for i, _ in values), tuple(v for _, v in values)))
        return col, entry

    def change(self, col: int, spec: _ChangeSpec) -> int:
        entry, period = self.entries[col], self.cols[col].period
        earlier = _shift(period, spec.years) if period else None
        if earlier is None or earlier not in entry.get("periods", ()):
            raise DataError("no-period", metric=self.cols[col].id, periods=entry.get("periods", [])[-12:])
        self.changes.append(Change(col, spec.years, earlier, spec.unit))
        return len(self.changes) - 1


def _unknown_preset(metric_id: str) -> DataError:
    kind = metric_id.split(":", 1)[0]
    names = ([f"custom:{entry['criterion']['id']}" for entry in custom_criteria.presets()["presets"]] if kind == "custom"
             else [f"lens:{key}" for key in custom_criteria.LENS_PRESETS])
    return DataError("unknown-field", field=metric_id, didYouMean=difflib.get_close_matches(metric_id, names, n=3),
                     valid="describe_data(kind: 'custom') lists the presets")


class _Scope:
    def __init__(self, words: str, regions: tuple[str, ...] | None = None, ids: tuple[str, ...] | None = None,
                 pct_source: str | None = None, region_codes: tuple[str, ...] | None = None):
        self.words, self.regions, self.ids, self.pct_source = words, regions, ids, pct_source
        self.region_codes = region_codes  # for the coverage guard; None = England


def _region(text: str) -> str | None:
    wanted = " ".join(text.split()).lower()
    return next((code for code, name in coverage.REGIONS.items() if wanted in (code.lower(), name.lower())), None)


def _scope(context: ToolContext, value: Any, served: scope.Scope) -> tuple[_Scope, list[str]]:
    caveats: list[str] = []
    served_codes = served.regions
    if value is None:
        value = "england" if served_codes is None else (list(served_codes) if len(served_codes) > 1 else
                                                        served_codes[0])
    if isinstance(value, str) and value.strip().lower() == "england":
        if served_codes is not None:
            raise DataError("coverage", scope="england", coverage=served.covers,
                            hint=f"use scope: '{served.covers.lower()}'")
        return _Scope("England", pct_source="country"), caveats
    texts = [value] if isinstance(value, str) else list(value)
    if not 1 <= len(texts) <= 10:
        raise InvalidToolArguments("scope lists 1-10 ids")
    codes = [_region(text) for text in texts]
    if all(codes):
        outside = [code for code in codes if served_codes is not None and code not in served_codes]
        if outside:
            raise DataError("coverage", scope=coverage.REGIONS[outside[0]], coverage=served.covers,
                            hint=f"use scope: '{served.covers.lower()}'")
        words = ", ".join(coverage.REGIONS[code] for code in codes)
        return _Scope(words, regions=tuple(f"uk:region:{code}" for code in codes),
                      pct_source="region" if len(codes) == 1 else None, region_codes=tuple(codes)), caveats
    try:
        found = _area_refs(context, texts, "scope")
    except DataError as error:
        if error.code != "bad-id":
            raise
        # Agents send a borough or town by name; scope reads region names and typed ids only.
        name = error.fields.get("id")
        raise DataError("bad-id", id=name, hint=f"scope takes england, london, a region name or typed area ids "
                        f"(uk:lad:E09…); for a borough or town by name, search_places(q: '{name}') gives its id. "
                        f"{error.fields.get('hint', '')}".strip()) from None
    caveats.extend(item.ref.read_as for item in found if item.ref.read_as)
    codes = {item.ref.key.rsplit(":", 1)[1] if item.ref.kind == "rgn"
             else regions.region_of(context.reader._connect, item.ref.key) for item in found}
    # Without the area -> region map (before migration 103) the guard reads the served regions.
    region_codes = tuple(sorted(codes)) if None not in codes else served_codes
    return _Scope(", ".join(item.name for item in found), ids=tuple(item.ref.key for item in found),
                  region_codes=region_codes), caveats


def _area_refs(context: ToolContext, texts: list[str], section: str) -> list[Named]:
    """Typed area ids that exist and are served, with their names: `unsupported` for another kind, `not-found`
    otherwise (data_ids.resolve, as get reads them)."""
    refs = [data_ids.parse(text) for text in texts]
    for ref in refs:
        if ref.kind not in data_places.AREAS:
            raise DataError("unsupported", id=ref.public_id, section=section, kinds=list(data_places.AREAS))
    return data_ids.resolve(refs, context.reader, context.cancel)


def _check_ref(ref: str, served: scope.Scope) -> None:
    """A `vs` reference outside the served coverage is refused, as scope: 'england' is (the median would read
    rows the service withholds)."""
    outside = ((ref == "england" and served.regions is not None)
               or (ref == "london" and served.regions is not None and coverage.LONDON_REGION not in served.regions))
    if outside:
        raise DataError("coverage", ref=ref, coverage=served.covers, hint="use ref: 'scope'")


def _widest(shares: Mapping[str, float]) -> str | None:
    if shares.get(NATION, 0) >= COVERED or any(key.startswith("uk:country:") and share >= COVERED
                                                for key, share in shares.items()):
        return "England"
    names = [coverage.REGIONS.get(key.rsplit(":", 1)[1], key) for key, share in sorted(shares.items())
             if key.startswith("uk:region:") and share >= COVERED]
    return ", ".join(names) or None


def coverage_guard(metric_id: str, entry: Mapping[str, Any], where: _Scope) -> None:
    """`coverage` when the metric has values for under 90% of the scope's areas (a London-only metric with
    scope england is always refused, never answered for London alone). No coverage rows: nothing is checked."""
    rows = entry.get("coverage")
    if rows is None:
        return
    shares = {row["scopeId"]: row["share"] for row in rows}
    if where.region_codes is None:
        share = max([share for key, share in shares.items() if key == NATION or key.startswith("uk:country:")],
                    default=0)
    else:
        share = min(shares.get(f"uk:region:{code}", 0) for code in where.region_codes)
    if share >= COVERED:
        return
    widest = _widest(shares)
    hint = (f"use scope: '{widest.lower()}', or a metric covering England" if widest and "," not in widest
            else "use a scope the metric covers, or a metric covering England")
    raise DataError("coverage", metric=metric_id, coverage=widest or "none", hint=hint)


# --- the plan ---------------------------------------------------------------------------------------------------

def _plan(context: ToolContext, catalogue: Mapping[str, Any], args: QueryInput, where: _Scope,
          served: scope.Scope, page_size: int) -> tuple[Plan, _Resolver, dict]:
    level = kinds.normalise(args.level)
    resolve = _Resolver(context, catalogue, args.period)
    filters, places, shown = [], [], []
    for raw in args.filters or []:
        model = _filter_model(raw)
        if isinstance(model, _Places):
            spec = model.places
            if spec.category is None and spec.brand is None:
                raise InvalidToolArguments("a places filter names a category or a brand")
            category = data_places.check_category(context, spec.category, catalogue["productReleaseId"])
            brand_categories = () if spec.brand is None else data_places.brand_categories(
                context, spec.brand, catalogue["productReleaseId"])
            places.append(Places(category, spec.brand, spec.within_m, brand_categories))
            filters.append({"kind": "places", "places": len(places) - 1, "min": spec.min, "max": spec.max})
        elif isinstance(model, (_In, _NotIn)):
            ids = model.in_ if isinstance(model, _In) else model.not_in
            found = _area_refs(context, ids, "filters")
            filters.append({"kind": "in" if isinstance(model, _In) else "not_in",
                            "ids": [item.ref.key for item in found]})
        elif isinstance(model, _Custom):
            col = resolve.col(f"custom:{model.custom}", level)
            filters.append({"kind": "value", "col": col, "min": model.min, "max": model.max})
            shown.append(col)
        elif isinstance(model, _Change):
            col = resolve.col(model.metric, level)
            change = resolve.change(col, model.change)
            filters.append({"kind": "change", "change": change, "min": model.change.min, "max": model.change.max})
            shown.append(col)
        else:
            if isinstance(model, _Vs):
                _check_ref(model.ref, served)
            col = resolve.col(model.metric, level)
            item = {"kind": {_Value: "value", _Pct: "pct", _Vs: "vs"}[type(model)], "col": col,
                    **model.model_dump(exclude={"metric"})}
            filters.append(item)
            shown.append(col)
    sort = _sort(args.sort, resolve, filters, level)
    stats: list[tuple[str, int | None]] = []
    for raw in args.fields or []:
        if isinstance(raw, str):
            shown.append(resolve.col(raw, level))
        else:
            stat = _model(_Stat, raw, "field")
            stats.append((stat.stat, _stat_col(resolve, stat.stat, stat.metric, level)))
    if sort["kind"] == "pending" and shown:  # no filter on a metric: the first field's, better end first
        sort = {"kind": "metric", "col": shown[0], "desc": _default_desc(resolve.cols[shown[0]])}
    if not resolve.cols:
        raise InvalidToolArguments("name a metric to filter or sort by (describe_data lists them)")
    carrier = min((col.carrier for col in resolve.cols), key=CARRIERS.index)
    level = level or resolve.cols[0].carrier
    if LEVELS.index(level) < LEVELS.index(carrier):
        raise DataError("unsupported", metric=next(col.id for col in resolve.cols if col.carrier == carrier),
                        level=level, levels=list(LEVELS[LEVELS.index(carrier):]))
    grouped = LEVELS.index(level) > LEVELS.index(carrier)
    group_filters = []
    for raw in args.group_filters or []:
        item = _model(_GroupFilter, raw, "group filter")
        if not grouped:
            raise DataError("unsupported", section="group_filters", level=level,
                            hint=f"group filters need a level above {carrier}")
        group_filters.append({"stat": item.stat, "col": _stat_col(resolve, item.stat, item.metric, level),
                              "min": item.min, "max": item.max})
    if stats and not grouped:
        raise DataError("unsupported", section="fields", level=level, hint=f"group stats need a level above {carrier}")
    if sort["kind"] == "stat" and not grouped:
        raise DataError("unsupported", section="sort", level=level,
                        hint=f"sort by stat needs a level above {carrier}; sort {{metric: <id>}} sorts rows")
    for col, entry in zip(resolve.cols, resolve.entries):
        if col.values is None and col.gaps is None:  # a gap metric answers its rows, each missing one with its reason
            coverage_guard(col.id, entry, where)
    shown = list(dict.fromkeys(shown + ([sort["col"]] if sort.get("col") is not None else []) + sort.get("cols", [])))
    if grouped:  # every shown metric as the group's own figure, first; asked stats after
        explicit = {col for stat, col in stats if stat == "value"}
        stats = [("value", col) for col in shown if col not in explicit] + stats
        if sort.get("kind") == "metric":
            sort = {**sort, "kind": "stat", "stat": "value"}
        if sort.get("col") is None and sort["kind"] == "stat":
            sort["row_col"] = shown[0] if shown else 0
    plan = Plan(release=catalogue["productReleaseId"], carrier=carrier, level=level, cols=resolve.cols, sort=sort,
                changes=resolve.changes, places=places, filters=filters, group_filters=group_filters,
                group_stats=stats, served_regions=_served_regions(served), scope_regions=where.regions,
                scope_ids=where.ids, pct_source=where.pct_source, limit=page_size,
                offset=(args.page - 1) * page_size)
    return plan, resolve, {"shown": shown, "filter_cols": [f["col"] for f in filters if "col" in f]}


def _served_regions(served: scope.Scope) -> tuple[str, ...] | None:
    """The stored ids of the regions the service covers; None for all of England."""
    return None if served.regions is None else tuple(f"uk:region:{code}" for code in served.regions)


def _default_desc(col: Col) -> bool:
    return col.better != "lower"


def _sort(raw: dict | None, resolve: _Resolver, filters: list[dict], level: str | None) -> dict:
    if raw is None:
        cols = [f["col"] for f in filters if "col" in f] + [change.col for change in resolve.changes]
        if not cols:
            return {"kind": "pending"}
        return {"kind": "metric", "col": cols[0], "desc": _default_desc(resolve.cols[cols[0]])}
    sort = _model(_Sort, raw, "sort")
    named = [key for key in ("metric", "deviation", "standing") if getattr(sort, key) is not None]
    if sort.stat is not None:
        col = _stat_col(resolve, sort.stat, sort.metric, level)
        desc = (sort.dir == "desc" if sort.dir else
                _default_desc(resolve.cols[col]) if col is not None and sort.stat in ("value", "median", "mean", "p25", "p75")
                else True)
        return {"kind": "stat", "stat": sort.stat, "col": col, "desc": desc}
    if len(named) != 1:
        raise InvalidToolArguments("sort names one of metric, stat (with metric), deviation or standing")
    if sort.standing is not None:
        cols = [resolve.col(metric_id, level) for metric_id in sort.standing]
        return {"kind": "standing", "cols": cols, "desc": sort.dir != "asc"}
    col = resolve.col(sort.metric or sort.deviation, level)
    desc = sort.dir == "desc" if sort.dir else _default_desc(resolve.cols[col])
    return {"kind": "metric" if sort.metric else "deviation", "col": col, "desc": desc}


# --- answer -----------------------------------------------------------------------------------------------------

def _num(value: Any) -> Any:
    if value is None:
        return None
    value = float(value)
    rounded = round(value, 2) if abs(value) < 100 else round(value)
    return int(rounded) if float(rounded).is_integer() else rounded


def _url(stored_id: str) -> str:
    if stored_id.startswith("uk:region:"):
        site = share_links.site_url()
        return f"{site}/area/london" if stored_id.endswith(coverage.LONDON_REGION) else f"{site}/rankings"
    return share_links.area_url(stored_id)


def _change_key(resolve: _Resolver, change: Change) -> str:
    return f"{resolve.cols[change.col].id}.change{change.years}y"


def _place_key(spec: Places) -> str:
    what = spec.category or (spec.brand or "").lower().replace(" ", "-")
    return f"places.{what}" + (f".{spec.within_m}m" if spec.within_m else "")


def _stat_key(resolve: _Resolver, stat: str, col: int | None) -> str:
    if col is None:
        return stat
    metric_id = resolve.cols[col].id
    return metric_id if stat == "value" else f"{metric_id}.{stat}"


LEVEL_WORDS = {"lad": "council", "rgn": "region"}


def _method(row: Mapping[str, Any], n: int, plan: Plan) -> str:
    """How group row's stat n (a value) was made: "official: <source>", or "weighted mean of N LSOAs by <weight>"."""
    col = plan.cols[plan.group_stats[n][1]]
    if row.get(f"go{n}"):
        return f"official: {official_of(col, plan.level)[2]}"
    count = int(row.get(f"gn{n}") or 0)
    rows = plan.carrier.upper() + ("s" if count != 1 else "")
    return f"weighted mean of {count:,} {rows} by {weight_of(col, plan.carrier)}"


def _method_def(col: Col, plan: Plan) -> str:
    """The defs' method for a group's own figure of col: the publisher's where it gives one, else the weighted mean."""
    group, rows, weight = LEVEL_WORDS.get(plan.level, plan.level), plan.carrier.upper(), weight_of(col, plan.carrier)
    found = official_of(col, plan.level)
    if found is not None:
        return (f"official where {found[2]} publishes the {group}'s figure, else the weighted mean of its {rows}s by "
                f"{weight}; items[].method says which")
    return (f"weighted mean of all the {group}'s {rows}s with a value (filters aside), each weighed by its {weight}; "
            "items[].method gives the count")


def _row_facts(row: Mapping[str, Any], plan: Plan, resolve: _Resolver, shown: list[int]) -> dict:
    facts = {}
    for i in shown:
        value = row.get(f"m{i}")
        if value is None:
            if row.get(f"xk{i}") and row.get(f"xv{i}") is not None:  # an estimate or last-known figure: never rated
                facts[plan.cols[i].id] = [_num(row[f"xv{i}"])]
            elif row.get(f"xr{i}"):
                facts[plan.cols[i].id] = [None]
            continue
        stars = rating(row.get(f"s{i}")) if plan.cols[i].better else None
        facts[plan.cols[i].id] = [_num(value)] + ([stars] if stars is not None else [])
    for j, change in enumerate(plan.changes):
        if row.get(f"d{j}") is not None:
            facts[_change_key(resolve, change)] = [_num(row[f"d{j}"])]
    for k, spec in enumerate(plan.places):
        if row.get(f"n{k}") is not None:
            facts[_place_key(spec)] = [int(row[f"n{k}"])]
    return facts


def _months(values: Any) -> list[str]:
    return [str(value)[:7] for value in values or ()]


def _row_gaps(row: Mapping[str, Any], plan: Plan, shown: list[int], caveats: dict) -> dict:
    """A row's gap metrics: `why` for a missing figure, `quality` for a stand-in, and one caveat per force and kind
    into `caveats` (crime_gap's force and months)."""
    why, quality = {}, {}
    for i in shown:
        col = plan.cols[i]
        if col.gaps is None or not row.get(f"xr{i}"):
            continue
        kind = row.get(f"xk{i}")
        gap = {"force_name": row.get(f"xf{i}"), "reason": row[f"xr{i}"], "missing": _months(row.get(f"xm{i}")),
               "months_present": row.get(f"xn{i}"), "period": col.period or "",
               "last_known_from": _months([row.get(f"xa{i}")])[0] if row.get(f"xa{i}") else None,
               "last_known_to": _months([row.get(f"xb{i}")])[0] if row.get(f"xb{i}") else None}
        if kind and row.get(f"xv{i}") is not None:
            quality[col.id] = kind
        elif row.get(f"m{i}") is None:
            why[col.id] = GAP_REASON
        else:
            continue
        caveats.setdefault((col.id, gap["force_name"], kind, gap["reason"]),
                           f"{col.id}: " + safety.gap_caveat(gap, kind))
    return {**({"why": why} if why else {}), **({"quality": quality} if quality else {})}


def _group_methods(row: Mapping[str, Any], plan: Plan, resolve: _Resolver) -> dict:
    return {_stat_key(resolve, stat, col): _method(row, n, plan) for n, (stat, col) in enumerate(plan.group_stats)
            if stat == "value" and row.get(f"g{n}") is not None}


def _group_facts(row: Mapping[str, Any], plan: Plan, resolve: _Resolver) -> dict:
    facts = {}
    for n, (stat, col) in enumerate(plan.group_stats):
        value = row.get(f"g{n}")
        if value is None or stat == "standing":
            continue
        better = plan.cols[col].better if col is not None else None
        stars = None
        if stat == "best10":
            stars = rating(value)
        elif better and row.get(f"gq{n}") is not None and (row.get("total") or 0) > 1:  # one group: no standing
            stars = rating(row[f"gq{n}"] if better == "higher" else 100 - row[f"gq{n}"])
        facts[_stat_key(resolve, stat, col)] = [_num(value)] + ([stars] if stars is not None else [])
    return facts


def _defs(answer_keys: set[str], plan: Plan, resolve: _Resolver, where: _Scope) -> dict:
    defs = {}
    for i, (col, entry) in enumerate(zip(plan.cols, resolve.entries)):
        source = entry.get("provenance", {}).get("sourceName") or entry.get("src", {}).get("name")
        base = {"what": entry.get("label") or col.id, "unit": entry.get("unit"), "period": col.period,
                "level": col.carrier, "ref": where.words, "src": source,
                "better": col.better or "neutral"}
        if entry.get("provenance"):  # a catalogue metric (not custom: or lens:): its one-line defs and references
            measures, not_ = data_catalogue.texts(entry)
            refs = data_catalogue.references(entry, where.region_codes or ())
            base = compact({**base, "measures": measures, "not": not_ or None,
                            "refs": refs if refs and refs.get("period") == col.period else None})
        for key in answer_keys:
            if key == col.id:
                defs[key] = {**base, "method": _method_def(col, plan)} if plan.grouped else base
            elif key.startswith(col.id + "."):
                stat = key[len(col.id) + 1:]
                what = (f"change in {base['what']} over {stat[6:-1]} years" if stat.startswith("change")
                        else f"{stat} of {base['what']} across the group's {col.carrier.upper()}s passing the "
                             "filters")
                defs[key] = {**base, "what": what}
    for key in answer_keys - set(defs):
        if key.startswith("places."):
            defs[key] = {"what": "places counted " + ("within the metres given of the area's centre"
                                                      if key.endswith("m") and key.split(".")[-1][:-1].isdigit()
                                                      else "inside the area"),
                         "unit": "places", "src": "OpenStreetMap and the unified places table", "quality": "measured"}
        elif key in ("count", "fit_share"):
            defs[key] = {"what": "rows passing every filter" if key == "count" else "share of the group's rows "
                         "passing every filter", "unit": "rows" if key == "count" else "0-1"}
    return defs


def _sources(resolve: _Resolver, plan: Plan) -> list[dict]:
    rows: dict[str, dict] = {}
    for entry in resolve.entries:
        provenance = entry.get("provenance")
        if provenance:
            rows.setdefault(provenance.get("release") or provenance.get("sourceName"),
                            {"name": provenance.get("sourceName"), "url": provenance.get("sourceUrl"),
                             "release": provenance.get("release")})
        elif entry.get("src"):
            rows.setdefault("osm", {"name": entry["src"]["name"], "url": entry["src"]["url"]})
    if plan.places:
        osm = custom_criteria.OSM_SOURCE
        rows.setdefault("osm", {"name": osm["name"], "url": osm["url"]})
    return list(rows.values())


def _cache_key(args: QueryInput, release: str, served: scope.Scope) -> tuple:
    text = json.dumps(args.model_dump(exclude_none=True, by_alias=True), sort_keys=True, separators=(",", ":"))
    # Every flag the answer depends on: the cache is read before the metrics are resolved, so a call that may not
    # see a hidden metric must never be served the answer of one that may.
    return (release, text, served.id, served.regions, feature_flags.census_ranked(),
            tuple(sorted(feature_flags.hidden_metrics())), _gap_kinds("crime"))


def query(context: ToolContext, args: QueryInput, export: bool = False) -> dict:
    """One page of the query. export: the CSV route's call (GET /api/v2/query.csv): one page of up to
    data_csv.CSV_ROWS rows, the export's timeout, no size budget and no cache."""
    expanded = data_saved.expand(args.model_dump(exclude_none=True, exclude_unset=True))
    args = QueryInput.model_validate(expanded)
    page_size, caveats = min(args.page_size, MAX_PAGE_SIZE), []
    if export:
        page_size = data_csv.CSV_ROWS
    elif args.page_size > MAX_PAGE_SIZE:
        caveats.append(f"page_size is at most {MAX_PAGE_SIZE}: pages of {MAX_PAGE_SIZE}")
    if args.kind == "school":
        return data_query_schools.query(context, args.model_copy(update={"page_size": page_size}))
    catalogue = context.reader.list_metrics(cancel=context.cancel)
    release = catalogue["productReleaseId"]
    served = scope.current()
    key = _cache_key(args, release, served)
    with _cache_lock:
        held = None if export else _cache.get(key)
    if held is not None and time.monotonic() - held[0] < CACHE_SECONDS:
        return copy.deepcopy(held[1])
    if args.release and args.release != release:
        caveats.append(f"The release changed since page 1 ({args.release} → {release}): rows may have moved "
                       "between pages; start again from page 1 for a stable list.")
    # Ids, metrics and categories are checked before the query's connection is taken: each check reads through
    # its own (cached) call, so a request never holds two pool connections at once.
    where, scope_caveats = _scope(context, args.scope, served)
    plan, resolve, meta = _plan(context, catalogue, args, where, served, page_size)
    if plan.sort["kind"] == "pending":
        raise InvalidToolArguments("name a metric to filter or sort by (describe_data lists them)")
    with context.reader._connect() as connection:
        begin_read_only(connection, **({"timeout_ms": data_csv.CSV_TIMEOUT_MS} if export else {}))
        if any(spec.within_m for spec in plan.places):
            statement, params = compile_plan(plan, mode="count")
            candidates = run(connection, statement, params)[0]["n"]
            if candidates > MAX_PLACE_CANDIDATES:
                raise DataError("too-broad", rows=candidates,
                                hint=f"a place filter with within_m runs on at most {MAX_PLACE_CANDIDATES:,} areas: "
                                     "narrow the scope or the other filters, or count places inside the area "
                                     "(no within_m)")
        statement, params = compile_plan(plan)
        rows = run(connection, statement, params)
        standouts = []
        want_standouts = plan.grouped and args.standouts is not False and rows
        if want_standouts:
            statement, params = compile_plan(plan, mode="standouts", exclude_groups=tuple(row["id"] for row in rows))
            standouts = run(connection, statement, params)
        ids = ({row["id"] for row in rows} | {row["best"] for row in rows if row.get("best")}
               | {row["id"] for row in standouts} | {row["grp"] for row in standouts})
    area_names = data_places.area_names(context.reader, ids, context.cancel)
    answer = _answer(args, plan, resolve, meta, where, rows, standouts, area_names, page_size,
                     caveats + scope_caveats, release, export)
    if export:
        return answer
    with _cache_lock:
        if len(_cache) >= CACHE_ENTRIES:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (time.monotonic(), copy.deepcopy(answer))
    return answer


def group_row(context: ToolContext, region_id: str, metric_ids: list[str], level: str = "rgn") -> dict:
    """A region's (or, level "lad", a council's) layers for get([id], sections: ["layers"]) (tools registers the
    providers): each value is the area's own figure as query(level) gives it: official, else the
    weighted mean of its carrier rows. {"f": {metric: [value]}, "fit": "rows/rows", "defs": {...},
    "method": {metric: "official" | "weighted mean of N LSOAs"}}; {} when the region has no rows."""
    answer = query(context, QueryInput(level=level, scope=region_id, fields=metric_ids[:12],
                                       sort={"metric": metric_ids[0]}, standouts=False))
    item = next(iter(answer["value"]["items"]), None)
    if item is None:
        return {}
    return {"f": item["f"], "fit": item.get("fit"), "defs": answer["defs"], "method": item.get("method") or {}}


def _named(stored_id: str | None, area_names: Mapping[str, Named]) -> dict | None:
    if stored_id is None:
        return None
    named = area_names.get(stored_id)
    if named is None:  # an id the names lookup does not hold: its public form, no name
        return {"id": data_ids.parse(stored_id).public_id}
    return {"id": named.ref.public_id, "name": named.name}


def _answer(args: QueryInput, plan: Plan, resolve: _Resolver, meta: dict, where: _Scope, rows: list[dict],
            standouts: list[dict], area_names: Mapping[str, Named], page_size: int, caveats: list[str],
            release: str, export: bool = False) -> dict:
    items, gap_caveats = [], {}
    for row in rows:
        item = {**_named(row["id"], area_names), "rank": row["rnk"], "url": _url(row["id"])}
        if plan.grouped:
            item["f"] = _group_facts(row, plan, resolve)
            item["method"] = _group_methods(row, plan, resolve) or None
            item["fit"] = f"{row['fit']}/{row['grp_n']}"
            item["best"] = _named(row.get("best"), area_names)
        else:
            item["f"] = _row_facts(row, plan, resolve, meta["shown"])
            item.update(_row_gaps(row, plan, meta["shown"], gap_caveats))
        items.append({key: value for key, value in item.items() if value is not None})
    caveats = caveats + list(gap_caveats.values())
    total = rows[0]["total"] if rows else (0 if args.page == 1 else None)
    if not rows and args.page > 1:
        caveats.append("This page is past the last row; page 1 holds the first rows.")
    value = {"level": plan.level, "scope": where.words, **({"total": total} if total is not None else {}),
             "items": items}
    if standouts:
        value["standouts"] = [{**_named(row["id"], area_names), "parent": _named(row["grp"], area_names)}
                              for row in standouts]
    keys = {key for item in items for key in item.get("f", {})}
    more = total is not None and plan.offset + len(rows) < total
    download = data_csv.download_url(args.model_dump(exclude_none=True, by_alias=True))
    if download is None:
        caveats.append("The query is too long for a download link; pages hold every row.")
    answer = wrap(value, schema_version=SCHEMA_VERSION, defs=compact(_defs(keys, plan, resolve, where)),
                  sources_=compact(_sources(resolve, plan)), caveats=caveats, page=[args.page, page_size],
                  total=total, next_={"page": args.page + 1, "release": release} if more else None)
    if download is not None:
        answer["download"] = download
    return answer if export else _within_budget(answer, plan, meta)


def _within_budget(answer: dict, plan: Plan, meta: dict) -> dict:
    """§10: a page over 12 KB loses the f keys outside filters and sort, then standouts down to 1."""
    if size(answer) <= BUDGET:
        return answer
    kept = {plan.cols[i].id for i in meta["filter_cols"]}
    if plan.sort.get("col") is not None:
        kept.add(plan.cols[plan.sort["col"]].id)
    dropped: dict[str, None] = {}
    for item in answer["value"]["items"]:
        dropped.update(dict.fromkeys(key.split(".")[0] for key in item.get("f", {})
                                     if key.split(".")[0] not in kept and not key.startswith("places.")))
        item["f"] = {key: fact for key, fact in item.get("f", {}).items() if key.split(".")[0] in kept
                     or key.startswith("places.")}
        if "method" in item:
            item["method"] = {key: text for key, text in item["method"].items() if key in item["f"]}
    answer["defs"] = {key: entry for key, entry in answer["defs"].items()
                      if any(key in item["f"] for item in answer["value"]["items"])}
    if size(answer) > BUDGET and len(answer["value"].get("standouts", [])) > 1:
        answer["value"]["standouts"] = answer["value"]["standouts"][:1]
    answer["truncated"] = True
    if dropped:  # each field by name: an assistant that asked for it must not read it as missing data
        answer["caveats"].append(f"Left out to keep the page small: {', '.join(dropped)} (the filters' and sort's "
                                 "facts stay); fewer fields or a smaller page_size keep them.")
    return answer

