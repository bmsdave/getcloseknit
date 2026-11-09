"""query(kind: "school") (§7.2 school filters): the grammar as one rank_schools request, run by school_rank.rank.

The request goes through `reader.rank_schools`, the call behind the web's /schools/rank and the rank_schools tool, so
query and rank_schools give one order by construction; the answer echoes the request (`as`) so it can be checked.
`saved: "school:<axis>"` reads the site's own ranking (`reader.school_ranking`, /api/v1/school-rankings/{axis}).
"""
from __future__ import annotations

import difflib
from typing import Any, Literal

from pydantic import Field, ValidationError

from . import coverage, data_ids, data_places, school_filter, school_rank, schools, scope, share_links
from .data_envelope import DataError, compact, wrap
from .toolspec import InvalidToolArguments, StrictInput, ToolContext

SCHEMA_VERSION = "tool-query.v1"
DEFAULT_MEASURE = {"primary": "ks2-rwm-expected", "secondary": "ks4-attainment8"}
NEAR_METRES = 1500


class _Phase(StrictInput):
    phase: Literal["primary", "secondary", "all"]


class _Ofsted(StrictInput):
    ofsted: list[Literal[school_filter.OFSTED_IDS]] = Field(min_length=1, max_length=6)  # type: ignore[valid-type]


class _Measure(StrictInput):
    measure: str
    min: float | None = None
    max: float | None = None


class _Near(StrictInput):
    near: str
    within_m: int = Field(default=NEAR_METRES, ge=200, le=5000)


_FILTERS = {"phase": _Phase, "ofsted": _Ofsted, "measure": _Measure, "near": _Near}


def _filter(raw: Any) -> StrictInput:
    key = next((key for key in _FILTERS if isinstance(raw, dict) and key in raw), None)
    if key is None:
        raise InvalidToolArguments("school filters are {phase}, {ofsted: [grades]}, {measure, min|max} or "
                                   "{near, within_m}; area metrics are kind: 'area'")
    try:
        return _FILTERS[key].model_validate(raw)
    except ValidationError as error:
        raise InvalidToolArguments(f"filter {raw}: {error.errors()[0]['msg']}") from error


def _measure(name: str) -> str:
    measure = school_rank.resolve_measure(name)
    if measure is None:
        raise DataError("unknown-field", field=name, didYouMean=_close_measures(name),
                        valid="describe_data(kind: 'school') lists every measure")
    return measure.id


def _close_measures(name: str) -> list[str]:
    return difflib.get_close_matches(name, [m.id for m in school_rank.RANKABLE_MEASURES], n=3)


def rank_request(args: Any, scope_ref: data_ids.Ref | None, council: str | None,
                 origin: tuple[float, float] | None = None, near_area: str | None = None) -> dict:
    """The rank_schools request for a school query (validated again by school_rank.validate_rank_request)."""
    filters = [_filter(raw) for raw in args.filters or []]
    phase = next((f.phase for f in filters if isinstance(f, _Phase)), None)
    ofsted = next((f.ofsted for f in filters if isinstance(f, _Ofsted)), None)
    near = next((f for f in filters if isinstance(f, _Near)), None)
    criteria = []
    if args.sort is not None:
        if "metric" not in args.sort or set(args.sort) - {"metric", "dir"}:
            raise InvalidToolArguments("a school query sorts by {metric: <measure>, dir?}")
        criterion = {"measure": _measure(args.sort["metric"]), "weight": 5}
        if args.sort.get("dir") in ("asc", "desc"):
            criterion["direction"] = "higher" if args.sort["dir"] == "desc" else "lower"
        criteria.append(criterion)
    for f in filters:
        if isinstance(f, _Measure):
            criterion = {"measure": _measure(f.measure), "weight": 1}
            criterion.update({key: value for key, value in (("must_min", f.min), ("must_max", f.max))
                              if value is not None})
            criteria.append(criterion)
    if not criteria:
        if phase not in DEFAULT_MEASURE:
            raise InvalidToolArguments("rank schools by a measure: sort {metric: <measure>} or a phase "
                                       "(primary or secondary) for its headline measure")
        criteria.append({"measure": DEFAULT_MEASURE[phase], "weight": 5})
    request: dict[str, Any] = {"criteria": criteria}
    if near is not None:
        request["pool"] = "near"
        request["radius_km"] = near.within_m / 1000
        if origin is not None:
            request["lat"], request["lng"] = origin
        else:
            request["area_id"] = near_area or near.near
    elif scope_ref is None or scope_ref.kind == "england":
        request["pool"] = "england"
    elif scope_ref.kind == "rgn":
        request["pool"], request["region"] = "region", scope_ref.key.rsplit(":", 1)[1]
    elif scope_ref.kind == "lad":
        request["pool"], request["council"] = "council", council
    elif scope_ref.kind == "lsoa":
        request["pool"], request["area_id"] = "near", scope_ref.key
    else:
        raise DataError("unsupported", id=scope_ref.public_id, section="scope", kinds=["england", "rgn", "lad", "lsoa"])
    if phase is not None:
        request["phase"] = phase
    if ofsted is not None:
        request["filter"] = "o." + ".".join(ofsted)
    request["limit"] = min(args.page * args.page_size, school_rank.MAX_LIMIT)
    return request


def _scope_ref(text: Any, served: scope.Scope) -> data_ids.Ref | None:
    if text is None:
        if served.regions is None:
            return None
        return data_ids.Ref("rgn", f"uk:region:{served.regions[0]}", f"uk:rgn:{served.regions[0]}")
    if isinstance(text, list):
        raise DataError("unsupported", id=",".join(text), section="scope", kinds=["one area id"])
    lowered = text.strip().lower()
    if lowered == "england":
        return data_ids.Ref("england", "england", "england")
    code = next((code for code, name in coverage.REGIONS.items() if lowered in (code.lower(), name.lower())), None)
    if code is not None:
        return data_ids.Ref("rgn", f"uk:region:{code}", f"uk:rgn:{code}")
    return data_ids.parse(text)


def _url(urn: str) -> str:
    return f"{share_links.site_url()}/school/{urn}"


def query(context: ToolContext, args: Any) -> dict:
    page_size = args.page_size
    offset = (args.page - 1) * page_size
    if args.saved:
        return _saved(context, args, args.saved.split(":", 1)[1], offset)
    served = scope.current()
    ref = _scope_ref(args.scope, served)
    council, origin, near_area = None, None, None
    if ref is not None and ref.kind in data_places.AREAS:
        data_ids.resolve([ref], context.reader, context.cancel)
        if ref.kind == "lad":  # the council pool matches the schools' local authority by its official name
            council = context.reader.area_lookup([ref.key], cancel=context.cancel)["places"][ref.key]["name"]
    near = next((raw for raw in args.filters or [] if isinstance(raw, dict) and "near" in raw), None)
    if near is not None:
        near_ref = data_ids.parse(near["near"])
        if near_ref.kind == "lsoa":  # rank_schools reads an LSOA's own point; a bare code is read as its stored id
            near_area = data_ids.resolve([near_ref], context.reader, context.cancel)[0].ref.key
        else:
            with context.reader._connect() as connection:
                origin = data_places._origin(connection, near["near"], served)
    request = rank_request(args, ref, council, origin, near_area)
    shown, skipped, unknown = _fields(args.fields)
    payload = context.reader.rank_schools(request, cancel=context.cancel)
    rows = payload["schools"][offset:offset + page_size]
    facts, withheld = _facts(context, shown, rows)
    items = [{"id": f"school:{row['urn']}", "name": row["name"], "rank": row.get("rank", offset + index + 1),
              "score": row.get("score"), "url": _url(row["urn"]),
              **({"f": facts[row["urn"]]} if shown else {})} for index, row in enumerate(rows)]
    total = payload.get("rankedCount", len(payload["schools"]))
    more = offset + len(rows) < min(total, school_rank.MAX_LIMIT)
    body = wrap(
        {**compact({"kind": "school", "scope": payload.get("pool", {}).get("label"), "total": total}),
         "items": compact(items, keep_null=lambda key: key in shown)},
        schema_version=SCHEMA_VERSION, defs={"score": {"what": "weighted mean of the measures' percentiles among "
                                                               "the pool's schools", "unit": "0-100",
                                                       "better": "high"}, **_defs(shown)},
        page=[args.page, page_size], total=total,
        next_={"page": args.page + 1, "release": payload["productReleaseId"]} if more else None,
        withheld=[*(payload.get("withheld") or ()), *(["pupilMixRanked"] if withheld else [])],
        sources_=[{"release": release} for release in payload.get("sources", [])],
        caveats=[*payload.get("caveats", []), *payload.get("warnings", []), *_skipped_caveats(skipped, withheld, unknown)])
    body["as"] = {"tool": "rank_schools", "args": request}
    return body


def _fields(fields: list | None) -> tuple[list[str], list[Any], list[str]]:
    """(measure ids to show per school, the fields a school row cannot carry: group stats, the names that are no
    school measure). A field the row cannot carry is named in a caveat, never a reason to refuse the query."""
    shown, skipped, unknown = [], [], []
    for raw in fields or []:
        if not isinstance(raw, str):
            skipped.append(raw)
        elif (measure := school_rank.resolve_measure(raw)) is None:
            unknown.append(raw)
        else:
            shown.append(measure.id)
    return list(dict.fromkeys(shown)), skipped, unknown


def _facts(context: ToolContext, shown: list[str], rows: list[dict]) -> tuple[dict[str, dict], list[str]]:
    """urn -> {measure id: value} for the page's schools: a ranked measure's value from the row's parts, the others
    read for these schools alone (school_rank.measure_values); a school without a figure has null."""
    if not shown:
        return {}, []
    ranked = {row["urn"]: {part["measure"]: part.get("value") for part in row.get("parts", [])} for row in rows}
    unread = [measure_id for measure_id in shown if not any(measure_id in parts for parts in ranked.values())]
    loaded, withheld = {}, []
    if unread:
        with context.reader._connect() as connection:
            loaded, withheld = school_rank.measure_values(connection, unread, [row["urn"] for row in rows])
    facts = {}
    for row in rows:
        own = ranked[row["urn"]]
        read = loaded.get(row["urn"], {})
        facts[row["urn"]] = {measure_id: own[measure_id] if measure_id in own else
                             (read[measure_id].get("value") if measure_id in read else None) for measure_id in shown}
    return facts, withheld


def _defs(shown: list[str]) -> dict[str, dict]:
    return {measure_id: {"label": school_rank.BY_ID[measure_id].label, "unit": school_rank.BY_ID[measure_id].unit,
                         "better": "high" if school_rank.BY_ID[measure_id].default_direction == "higher" else "low"}
            for measure_id in shown}


def _skipped_caveats(skipped: list[Any], withheld: list[str], unknown: list[str]) -> list[str]:
    caveats = []
    if unknown:
        named = [f"{name!r}" + (f" (did you mean {', '.join(close)}?)" if (close := _close_measures(name)) else "")
                 for name in unknown]
        caveats.append(f"Fields not shown: {', '.join(named)}: not a school measure; describe_data(kind: 'school') "
                       "lists every measure. Every item carries its id, name and site link.")
    if skipped:
        caveats.append(f"Fields not shown: {', '.join(repr(raw) for raw in skipped)}: group stats need area rows "
                       "(kind: 'area' with a level); a school row carries measure ids.")
    if withheld:
        caveats.append(f"{', '.join(withheld)}: pupil-mix measures, null while {school_rank.PUPIL_MIX_FLAG} is off; "
                       "a school's card (get school:<urn>) describes its pupils.")
    return caveats


def _saved(context: ToolContext, args: Any, axis: str, offset: int) -> dict:
    phase = next((raw["phase"] for raw in args.filters or [] if isinstance(raw, dict) and "phase" in raw), "secondary")
    limit = min(offset + args.page_size, schools.RANKING_LIMIT)
    payload = context.reader.school_ranking(axis, phase, limit, cancel=context.cancel)
    rows = payload["rows"][offset:offset + args.page_size]
    items = [{"id": f"school:{row['urn']}", "name": row["name"], "rank": offset + index + 1, "value": row.get("value"),
              "year": row.get("year"), "url": _url(row["urn"])} for index, row in enumerate(rows)]
    total = payload.get("eligibleSchools")
    more = total is not None and offset + len(rows) < min(total, schools.RANKING_LIMIT)
    return wrap({**compact({"kind": "school", "ranking": axis, "phase": phase, "total": total}),
                 "items": compact(items)},
                schema_version=SCHEMA_VERSION, page=[args.page, args.page_size], total=total,
                next_={"page": args.page + 1, "release": payload["productReleaseId"]} if more else None,
                caveats=[*payload.get("caveats", []), *([
                    f"Fields not shown: {', '.join(repr(raw) for raw in args.fields)}: the site's ranking carries its "
                    "own value; a query with sort {metric} and fields shows them."] if args.fields else [])])
