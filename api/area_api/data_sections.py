"""The section registry of `get` (docs/architecture/mcp-data-api.md §6): each section is the web route's own call.

One number: every call below is the function the matching `api/area_api/app.py` route calls, with the same
arguments, and the routes `app._scoped` wraps add rankScope here too (`scoped`). test_data_sections checks each
call's answer equals the route's body. `register_provider` lets W2 and W3 add a kind's call (place, rgn layers).
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from . import area_pages, attribution, evidence, regions
from .data_ids import Named

Call = Callable[[Any, Named, Callable[[], bool] | None], dict]
AREAS = ("lsoa", "msoa", "lad")


@dataclass(frozen=True)
class Section:
    name: str
    calls: dict[str, Call]  # kind -> call(reader, named, cancel); the kinds a section exists for
    headline: tuple[str, ...] = ()  # the paths shown by default (empty: the first facts)
    descriptive: bool = False  # describes people: readable for one area, never compared or ranked
    note: str = field(default="", compare=False)

    @property
    def kinds(self) -> tuple[str, ...]:
        return tuple(self.calls)


def scoped(call: Call) -> Call:
    """A call with rankScope {code, name} added, as app._scoped wraps an area route (the in-scope check runs once per
    id when `get` resolves it)."""
    def run(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
        return regions.with_rank_scope(call(reader, named, cancel), reader._connect, named.area_id)
    return run


def _area(function: Callable[..., dict], *, connect: bool = False, uprn: bool = False, **kwargs: Any) -> Call:
    """function(reader or reader._connect, area id, [uprn,] cancel=cancel, **kwargs): an area route's call."""
    def run(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
        first = reader._connect if connect else reader
        if uprn:
            return function(first, named.area_id, _uprn(named), cancel=cancel, **kwargs)
        return function(first, named.area_id, cancel=cancel, **kwargs)
    return run


def _uprn(named: Named) -> str | None:
    return named.ref.key if named.ref.kind == "uprn" else None


def _for(kinds: tuple[str, ...], call: Call) -> dict[str, Call]:
    return {kind: call for kind in kinds}


def _module(name: str) -> Any:
    import importlib
    return importlib.import_module(f"area_api.{name}")


def _lazy(module: str, function: str) -> Callable[..., dict]:
    """A module function looked up at call time (tests patch the module's function, as the routes import it late)."""
    return lambda *args, **kwargs: getattr(_module(module), function)(*args, **kwargs)


def _reader_method(method: str, **kwargs: Any) -> Call:
    return lambda reader, named, cancel: getattr(reader, method)(named.area_id, cancel=cancel, **kwargs)


def _profile(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    # The route's ?period= is required: get's period, else this month (the latest on or before it).
    period = (named.extra or {}).get("period") or date.today().strftime("%Y-%m")
    return reader.get_profile(named.area_id, period, cancel=cancel)


def _market(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    from . import market_depth
    return market_depth.wrap_market(reader.get_market_depth(named.area_id, cancel=cancel),
                                    reader.list_metrics(cancel=cancel))


def _pack(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    from . import market_depth
    payload = reader.get_area_pack(named.area_id, None, cancel=cancel)
    return regions.with_rank_scope(market_depth.wrap_pack(payload, reader.list_metrics(cancel=cancel)),
                                   reader._connect, named.area_id)


def _noise(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    return reader.area_noise(named.area_id, _uprn(named), cancel=cancel)


def _flood(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    return _module("flood").area_flood(reader, named.area_id, _uprn(named), cancel=cancel)


def _recent_sales(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    return _module("market").recent_sales(reader, named.area_id, page=1, page_size=20, sort="nearest", cancel=cancel)


def _civic(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    from .civic import CivicReader
    civic = CivicReader(connect=reader._connect)
    if named.ref.kind == "pc":
        return civic.postcode(named.ref.key, cancel=cancel)
    return civic.area(named.area_id, cancel=cancel)


def _similar(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    from . import repository
    payload = reader.get_similar_areas(named.area_id, cancel=cancel)
    titles = repository.area_titles()  # as app._with_titles: the friendly title, else the official name
    for value in payload["values"]:
        value["title"] = titles.get(value["geographyId"])
        value["displayName"] = value["title"] or value.get("name")
    return payload


def _trail(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    return area_pages.trail(reader, named.area_id, cancel=cancel)


INSIDE_SQL = """-- data-sections:inside
SELECT g.id FROM area_geography g WHERE g.parent_id = %s ORDER BY g.id"""


def _inside(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    """The areas directly inside a region or LAD, by id with names (the hierarchy route's rows for one parent: the
    route itself answers a whole region, ≈1.5 MB)."""
    evidence._check_cancelled(cancel)
    with reader._connect() as connection:
        ids = [row["id"] for row in connection.execute(INSIDE_SQL, (named.ref.key,))]
    shown = reader.area_names(ids[:evidence.MAX_NAME_IDS], cancel=cancel)["names"] if ids else {}
    return {"count": len(ids), "areas": [{"id": area_id, "name": shown.get(area_id)} for area_id in ids]}


def _sector(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    return _module("zones_sector").sector(reader._connect, named.ref.key, cancel=cancel)


def _homes(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    payload = _module("property_profile").postcode_homes(reader._connect, named.ref.key, cancel=cancel,
                                                         include_sales=False)
    return attribution.with_home_sources(reader._connect, payload)


def _property(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    return attribution.with_home_sources(reader._connect, reader.get_property(named.ref.key, cancel=cancel))


def _home_profile(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    payload = _module("property_profile").property_profile(reader._connect, named.ref.key, cancel=cancel)
    return attribution.with_home_sources(reader._connect, payload)


def _address(named: Named) -> str:
    address = (named.extra or {}).get("addressId")
    if not address:
        raise evidence.AddressNotFound(f"no recorded address for {named.ref.public_id}")
    return address


def _history(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    return attribution.with_home_sources(reader._connect, reader.get_address_history(_address(named), cancel=cancel))


def _nearby_sales(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    return reader.get_nearby_sales(_address(named), cancel=cancel)


def _school(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    return reader.get_school(named.ref.key, cancel=cancel)


def _card(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    return reader.school_card(named.ref.key, cancel=cancel)


def _place(reader: Any, named: Named, cancel: Callable[[], bool] | None) -> dict:
    """A place's row as the id lookup read it, until W2's data_places.get_place is registered."""
    return {"name": named.name, **(named.extra or {}), "lsoa": named.area_id}


def _standard(name: str, module: str, function: str, kinds: tuple[str, ...] = AREAS, **options: Any) -> Section:
    return Section(name, _for(kinds, scoped(_area(_lazy(module, function)))), **options)


SECTIONS: tuple[Section, ...] = (
    _standard("standouts", "standouts", "area_standouts", headline=("tiles", "tags")),
    Section("profile", {**_for(AREAS, scoped(_profile)), "uprn": _home_profile}),
    _standard("layers", "layers", "area_layers", headline=("layers",)),
    Section("market-by-type", _for(AREAS, _area(_lazy("market", "area_market")))),
    Section("market", _for(("lsoa", "msoa"), _market)),
    Section("recent-sales", _for(("lsoa", "msoa"), _recent_sales)),
    Section("pack", _for(("lsoa", "msoa"), _pack)),
    _standard("safety", "safety", "area_safety", headline=("available", "period", "rate", "regionPercentile",
                                                            "trend.changePercent", "types")),
    Section("schools", _for(AREAS, _reader_method("area_schools")), headline=("radiusMetres", "schools")),
    Section("noise", _for(("lsoa", "msoa", "pc", "uprn"), _noise)),
    Section("nature", _for(("lsoa", "msoa", "lad", "uprn"),
                           scoped(_area(_lazy("nature", "area_nature"), connect=True, uprn=True)))),
    Section("people", _for(AREAS, scoped(_area(_lazy("people", "area_people"), connect=True))), descriptive=True),
    Section("places", _for(("lsoa", "msoa", "uprn"),
                           scoped(_area(_lazy("places", "area_places"), connect=True, uprn=True)))),
    Section("civic", _for((*AREAS, "pc"), _civic)),
    _standard("rents", "area_rents", "area_rents"),
    _standard("rent-trend", "rent_trend", "area_rent_trend"),
    _standard("hpi", "uk_hpi", "area_hpi"),
    Section("flood", _for(("lsoa", "msoa", "pc", "uprn"), _flood)),
    _standard("kids", "kids", "area_kids"),
    _standard("health", "health", "area_health"),
    _standard("location", "location", "area_location"),
    _standard("mobile", "mobile", "area_mobile"),
    _standard("pipeline", "pipeline", "area_pipeline"),
    Section("future-transport", _for(AREAS, _area(_lazy("future_transport", "area_future_transport")))),
    _standard("council-tax", "council_tax", "area_council_tax"),
    _standard("build-age", "build_age", "area_build_age"),
    _standard("planning-trends", "planning_trends", "area_planning_trends"),
    # Every Article 4 fact in the headline (r5: the first 12 facts stopped before article4Data and the other
    # directions, so an area under change-of-use directions read as having none).
    _standard("home", "home", "area_home", headline=(
        "borough.name", "extend.restrictedShare", "extend.conservationShare", "extend.article4Share",
        "extend.article4Data", "extend.otherArticle4.share", "extend.otherArticle4.count",
        "extend.otherArticle4.directions", "extend.listed.total", "broadband.share", "broadband.regionPercentile",
        "settled.share")),
    _standard("ownership", "ownership", "area_ownership"),
    _standard("short-lets", "short_lets", "area_short_lets"),
    _standard("hmo", "hmo", "area_hmo"),
    Section("similar", _for(("lsoa", "msoa"), _similar)),
    Section("trail", _for(AREAS, _trail)),
    Section("inside", _for(("rgn", "lad"), _inside)),
    Section("sector", {"sector": _sector}),
    Section("homes", {"pc": _homes}),
    Section("property", {"uprn": _property}),
    Section("history", {"uprn": _history}),
    Section("nearby-sales", {"uprn": _nearby_sales}),
    Section("school", {"school": _school}),
    Section("card", {"school": _card}, headline=(
        "school.name", "school.phase", "school.type", "school.status", "school.ageRange.from", "school.ageRange.to",
        "topBadge.isTop", "topBadge.reasons", "history.inspections")),
    Section("place", {"place": _place}),
)
REGISTRY: dict[str, Section] = {section.name: section for section in SECTIONS}


def register_provider(section: str, kind: str, call: Call) -> None:
    """Add (or replace) one kind's call of a section: W2's place and rgn layers, W3's wiring."""
    old = REGISTRY.get(section) or Section(section, {})
    REGISTRY[section] = Section(old.name, {**old.calls, kind: call}, old.headline, old.descriptive, old.note)


def for_kind(kind: str) -> list[Section]:
    """The sections a kind has, in registry order."""
    return [section for section in REGISTRY.values() if kind in section.calls]


def run(name: str, reader: Any, named: Named, cancel: Callable[[], bool] | None = None) -> dict:
    """One section's payload for a resolved id (the caller checked the kind has it)."""
    return REGISTRY[name].calls[named.ref.kind](reader, named, cancel)


def withheld_keys(payload: Mapping[str, Any]) -> bool:
    """Whether a payload withholds something behind a flag (its nulls are then kept: keys kept, values null)."""
    return bool(payload.get("withheld"))
