"""describe_data: the map of the database (docs/architecture/mcp-data-api.md §4), summary first.

describe_data() is one screen: the kinds with counts, metrics by theme with 1-3 headline ids, Census as one line,
places, schools and rankings as one line each, and which tool reads what. Deeper levels: a theme's metrics, Census
tables, the best matches of a query, a kind's sections and paths, place categories and brands, school measures,
custom presets, saved rankings. Every count is read from the catalogue or the database, never written in code.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any, Literal

from pydantic import Field

from . import guided
from . import custom_criteria, data_guides, data_sections, evidence, layers, regions, school_rank, schools, scope, zones_sector
from .data_envelope import compact, fit, size, sources, wrap
from .data_ids import KINDS
from .toolspec import StrictInput, ToolContext

SCHEMA_VERSION = "tool-describe-data.v1"
CENSUS = "census"
BUDGET = {"summary": 4096, "theme": 10240, "census": 4096, "query": 6144, "kind": 8192, "place": 3072,
          "school": 6144, "custom": 4096, "ranking": 3072, "guide": 8192, "questions": 8192}
TOP_PER_THEME, QUERY_MATCHES, BRANDS = 3, 5, 10
LEVELS_UP = {"lsoa": ["lsoa", "msoa", "lad", "rgn"], "msoa": ["msoa", "lad", "rgn"], "lad": ["lad", "rgn"]}
NATION = "uk:nation:E92000001"
# Places of worship are never listed (they describe people), as the places download leaves them out.
NEVER_PLACES = ("place_of_worship", "monastery", "religion")
TOOLS = {"describe_data": "what exists: themes, metrics, kinds, sections, places, schools",
         "get": "everything about 1-10 things by typed id",
         "query": "many areas or schools: filter, sort, group",
         "get_places": "the places themselves near a point or in an area",
         "find_areas": "home search: where to live"}
TOP_SORT = {metric_id: index for index, (metric_id, _) in enumerate(layers.OVERVIEW_LAYERS)}

# Every metric's one-line defs: what it measures, and what it is not (the nearby question it does not answer), so
# an agent names the metric it used and says when it differs from the question. A definition's own "measures" and
# "not" keys win; families (crime-<category>, wildlife-<species>, census-...) share a pattern.
TEXTS: dict[str, tuple[str, str]] = {
    "air-no2": ("modelled yearly mean NO2 at homes, µg/m³ (London only, 2022)",
                "not a measurement at a street or a home; not other pollutants"),
    "broadband-gigabit": ("% of premises where a gigabit line can be ordered (Ofcom)",
                          "not take-up or speed in use; at lad/rgn a median of LSOAs, not Ofcom's premises share"),
    "build-age": ("the era most of the area's homes were built in (VOA build periods)",
                  "not any one home's age; Georgian and Victorian are one class"),
    "council-tax-band-mean": ("average council tax band of the area's homes, A=1 to H=8 (1991 values)",
                              "not today's prices or the tax charged"),
    "crime": ("police-recorded offences in 12 months per 1,000 residents (police.uk, all forces in England)",
              "not anti-social behaviour or fraud; British Transport Police is on police.uk but left out; "
              "per type read crime-<type>"),
    "deprivation": ("the LSOA's Index of Multiple Deprivation decile (1 = most deprived)",
                    "not income alone; never a description of residents"),
    "flood-risk": ("% of homes in a medium or high flood band, rivers, sea or surface water (EA)",
                   "not insurance cost or flood history"),
    "food-hygiene": ("% of rated food places within 800 m with hygiene rating 4-5",
                     "not how many food places there are or their quality as food"),
    "future-station-distance": ("km to the nearest new station under construction or consented",
                                "not a station open today; proposed schemes are not counted"),
    "good-schools-nearby": ("count of state primaries within 1.5 km in England's top 25% (KS2)",
                            "not admission odds or catchment; not Ofsted"),
    "good-schools-nearby-secondary": ("count of state secondaries within 1.5 km in England's top 25% (Attainment 8)",
                                      "not admission odds or catchment; not Ofsted"),
    "gp-walk": ("straight-line walking minutes to the nearest GP practice",
                "not whether it takes new patients; not a routed walk"),
    "hmo-per-1000": ("licensed HMOs on the council register per 1,000 households (London)",
                     "not unlicensed shared houses; never who lives in them"),
    "hpi-change-10y": ("the borough's UK HPI change over 10 years, %", "not the neighbourhood's own price change"),
    "hpi-change-5y": ("the borough's UK HPI change over 5 years, %", "not the neighbourhood's own price change"),
    "income": ("ONS model-based household income, £ a year (MSOA)", "not any household's income; a model"),
    "mobile-4g-indoor": ("% of premises predicted to get 4G indoors from all four networks (borough)",
                         "not measured signal; not one network"),
    "mobile-5g-outdoor": ("% of premises predicted to get 5G outdoors from at least one network (borough)",
                          "not indoor coverage; not measured signal"),
    "nature-score": ("London rank of green land, street trees and nearby nature sites",
                     "London only; not rural countryside; for England use green-share or rural-share"),
    "noise": ("% of homes with modelled road or rail noise of 55 dB Lden or more (Defra)",
              "not aircraft noise or night-time nightlife; modelled, not measured"),
    "pipeline-homes-per-1000": ("net new homes permitted or being built per 1,000 homes (London)",
                                "not completions; dates slip"),
    "planning-home-works": ("home planning applications a year per 1,000 homes", "not approvals or building work done"),
    "planning-refusal-rate": ("% of decided home applications refused", "not what any one application will get"),
    "planning-renovation": ("how readily home works get permission (score)", "not a promise for any application"),
    "price-per-square-metre": ("12-month median £/m² of standard sales with an EPC floor area",
                               "not rent or rental value; not best value for renters; not one home's value"),
    "rent-change-1y": ("the borough's private rent change over 1 year (ONS PIPR)", "not asking rents today"),
    "rent-change-5y": ("the borough's private rent change over 5 years (ONS PIPR)", "not asking rents today"),
    "road-collisions": ("pedestrians and cyclists hurt in road collisions a year per 1,000 residents",
                        "not all collisions or drivers hurt"),
    "short-lets-per-1000": ("Airbnb listings per 1,000 homes (London)", "not lets actually booked"),
    "social-renting": ("% of households social renting (Census 2021)", "descriptive only: never ranked"),
    "station-access": ("median walking minutes from homes to the nearest station entrance",
                       "not trip time to anywhere; not service frequency"),
    "stock-value-per-square-metre": ("median last sale £/m² of every home, restated to today",
                                     "not a valuation; not rent"),
    "student-share": ("% of residents 16+ who were full-time students (Census 2021)", "descriptive only: never ranked"),
    "supermarket-walk": ("straight-line walking minutes to the nearest supermarket (OSM)",
                         "not a routed walk; not which brand"),
    "typical-price": ("median index-adjusted price of standard sales since 2023, all types",
                      "not a home's value; not £/m²; not rent"),
    "typical-price-detached": ("median index-adjusted price of detached house sales since 2023", "not a valuation"),
    "typical-price-flat": ("median index-adjusted price of flat sales since 2023", "not a valuation"),
    "typical-price-semi": ("median index-adjusted price of semi-detached sales since 2023", "not a valuation"),
    "typical-price-terraced": ("median index-adjusted price of terraced house sales since 2023", "not a valuation"),
    "typical-rent": ("the borough's mean private rent for a 2-bed, £ a month (ONS PIPR)",
                     "not asking rents for homes on the market; not a neighbourhood's own rent"),
    "typical-rent-1-bed": ("the borough's mean private rent for a 1-bed, £ a month (ONS PIPR)",
                           "not asking rents; not a neighbourhood's own rent"),
    "typical-rent-3-bed": ("the borough's mean private rent for a 3-bed, £ a month (ONS PIPR)",
                           "not asking rents; not a neighbourhood's own rent"),
    "gross-yield": ("the LAD's mean rent x 12 over its median sale price, all homes, % (ONS PIPR, Price Paid)",
                    "not a home's return; before costs and voids; for renters' value read typical-rent-*"),
    "gross-yield-flat": ("the LAD's mean flat rent x 12 over its median flat sale price, %",
                         "not a home's return; before costs and voids"),
    "green-share": ("% of land that is public greenspace, woodland or open natural land (OSM)",
                    "not farmland or private gardens; not how rural the area is (rural-share)"),
    "woodland-share": ("% of land that is woodland or forest (OSM)", "not street trees or parks"),
    "rural-share": ("% of output areas ONS classes as rural (Rural Urban Classification 2021)",
                    "not green space; not who lives there"),
    "rural-urban": ("the LSOA's ONS rural-urban class, 1 urban nearer a city to 6 smaller rural further",
                    "not an average: read rural-share above LSOA"),
}


def texts(metric: Mapping[str, Any]) -> tuple[str, str]:
    """(measures, not) for a catalogue metric: its definition's own keys, else TEXTS, else its family's pattern."""
    metric_id = metric["id"]
    own = TEXTS.get(metric_id)
    if own is None and metric_id == "crime-anti-social-behaviour":
        own = ("anti-social behaviour incidents police.uk logged in 12 months per 1,000 residents",
               "not recorded crime: never part of crime")
    elif own is None and metric_id.startswith("crime-"):
        category = (metric.get("shortLabel") or metric_id[6:].replace("-", " ")).lower()
        own = (f"police-recorded {category} in 12 months per 1,000 residents (police.uk)",
               "not other offence types; British Transport Police (on police.uk) left out; a rate, not a count")
    elif own is None and metric_id.startswith("wildlife-"):
        species = metric_id[9:].replace("-", " ")
        own = (f"how often {species} shows in wildlife records within 1 km (GBIF, 2021-2025)",
               "not a population count; more recording means more records")
    elif own is None and (metric.get("descriptiveOnly") or metric_id.startswith("census-")):
        own = (f"share of residents: {(metric.get('label') or metric_id).lower()} (Census 2021)",
               "descriptive only: never ranked, filtered or compared; not current")
    measures, not_ = own or ((metric.get("label") or metric_id), "")
    return metric.get("measures") or measures, metric.get("not") or not_


def references(metric: Mapping[str, Any], regions: Iterable[str] | None = None) -> dict | None:
    """The metric's England figure and, for the region codes given, each region's, named (definition.references):
    summed offences over residents for crime, the median of LADs for yields, summed land for green shares."""
    refs = metric.get("references")
    if not refs or refs.get("England") is None:
        return None
    from . import coverage
    out = {"England": refs["England"]}
    for code in regions or ():
        value = (refs.get("regions") or {}).get(code)
        if value is not None:
            out[coverage.region_name(code) or code] = value
    out["basis"] = refs.get("basis")
    out["gaps"] = refs.get("gaps")  # the LADs England and the regions leave out (crime: a force's missing months)
    out["period"] = refs.get("period")
    return compact(out)


class DescribeDataInput(StrictInput):
    kind: Literal["metric", "place", "school", "custom", "ranking", "guide", "questions", "rgn", "lad", "msoa", "lsoa",
                  "sector", "pc", "uprn"] | None = Field(
        default=None, description="[option] what to describe: metric (default), place categories, school measures, custom "
                                  "presets, saved rankings, guides, the guided questions, or an entity kind's sections and paths")
    theme: str | None = Field(default=None, max_length=60, description="[filter: exact] one theme (nature, census, ...)")
    query: str | None = Field(default=None, max_length=80, description=(
        "[search: contains] Any of the words, any case, in ids, labels, categories, brands and paths"))
    page: int = Field(default=1, ge=1, le=100, description="[paging] Page of a theme's metrics; next gives the following one.")


# Saved rankings (W2's data_saved): a provider returning {"rankings": [...]} when registered.
RANKINGS_PROVIDER: list[Callable[[ToolContext], dict]] = []


def theme_of(metric: Mapping[str, Any]) -> str:
    """A metric's theme: Census (descriptive) on its own, else its guide page (/guide/nature is nature)."""
    if metric.get("descriptiveOnly") or evidence.is_descriptive_only(metric["id"]):
        return CENSUS
    return (metric.get("methodologyPath") or "/other").rstrip("/").rsplit("/", 1)[-1]


def better(metric: Mapping[str, Any]) -> str | None:
    """The better end as the /layers tiles read it (layers.layer): low, high, or None for a neutral metric."""
    if metric.get("descriptiveOnly") or evidence.is_descriptive_only(metric["id"]):
        return None
    lower = metric["id"] in layers.LOWER_IS_BETTER or metric.get("direction") == "lower-is-better"
    if lower:
        return "low"
    return "high" if metric.get("direction") == "higher-is-better" else None


def coverage_words(rows: list[dict] | None) -> str | None:
    """The widest scope with a value in at least 90% of its areas, in words, with the share when below 1."""
    if not rows:
        return None
    shares = {row["scopeId"]: row["share"] for row in rows}

    def words(name: str, share: float) -> str:
        return name if share >= 0.995 else f"{name} ({round(share * 100)}%)"

    if shares.get(NATION, 0) >= 0.9:
        return words("England", shares[NATION])
    wide = [(scope_id, share) for scope_id, share in shares.items() if scope_id.startswith("uk:region:") and share >= 0.9]
    if wide:
        from . import coverage
        return ", ".join(words(coverage.region_name(scope_id.rsplit(":", 1)[1]) or scope_id, share)
                         for scope_id, share in wide)
    scope_id, share = max(shares.items(), key=lambda item: item[1])
    return words(scope_id, share)


def metric_def(metric: Mapping[str, Any], full: bool = False) -> dict:
    """A metric def: compact (id, label, unit, period, coverage, better) or full (§4 Metric def)."""
    descriptive = theme_of(metric) == CENSUS
    measures, not_ = texts(metric)
    row = {"id": metric["id"], "label": metric.get("shortLabel") or metric["label"], "unit": metric.get("unit"),
           "period": metric.get("defaultPeriod") or None, "coverage": coverage_words(metric.get("coverage")),
           "better": better(metric), "measures": measures, "not": not_ or None}
    if not full:
        return compact(row)
    read = [f"get: layers.{metric['id']}"] if descriptive else [f"query: {metric['id']}", f"get: layers.{metric['id']}"]
    return compact({**row, "what": metric.get("description"), "carrier": metric.get("carrier"),
                    "levels": LEVELS_UP.get(metric.get("carrier"), [metric.get("carrier")]),
                    "ownRows": metric.get("storedLevels"),
                    "refs": references(metric, (metric.get("references") or {}).get("regions") or ()),
                    "periods": metric.get("periods"), "ranksWithin": None if descriptive else "region",
                    "compareTo": None if descriptive else ["scope median", "London", "England"],
                    "source": (metric.get("provenance") or {}).get("sourceName"),
                    "descriptive": True if descriptive else None, "read": read})


def census_table(metric: Mapping[str, Any]) -> str:
    """A Census metric's table: the catalogue groups its metrics by short label ("Ethnic makeup")."""
    return metric.get("shortLabel") or metric["label"]


def _catalogue(context: ToolContext) -> dict:
    return context.reader.list_metrics(cancel=context.cancel)


def _matches(text: str, *fields: Any) -> int:
    words = [word for word in text.lower().split() if word]
    hay = [str(field or "").lower() for field in fields]
    return sum(3 if any(word in field for field in hay[:2]) else 1 if any(word in field for field in hay[2:]) else 0
               for word in words)


def _themes(metrics: list[dict]) -> dict[str, list[dict]]:
    themes: dict[str, list[dict]] = {}
    for metric in metrics:
        themes.setdefault(theme_of(metric), []).append(metric)
    return themes


def _top(metrics: list[dict]) -> list[str]:
    ranked = sorted(metrics, key=lambda metric: (TOP_SORT.get(metric["id"], len(TOP_SORT)), metrics.index(metric)))
    return [metric["id"] for metric in ranked[:TOP_PER_THEME]]


# Counts per kind in the served scope, read once per release (schools and sectors cut as /schools and /sectors
# are). Whole tables are estimated (pg_class.reltuples, ≈ in the answer), so only when every region is served.
COUNTS_SQL = f"""-- data-catalogue:counts
SELECT 'school' AS kind, count(*)::bigint AS n, false AS estimate FROM school s WHERE {schools.scope()}
UNION ALL SELECT 'sector', count(*)::bigint, false FROM postcode_sector s WHERE TRUE/*scope:s.borough_id*/"""
ESTIMATES_SQL = """-- data-catalogue:estimates
SELECT CASE c.relname WHEN 'place' THEN 'place' WHEN 'postcode_civic' THEN 'pc' ELSE 'uprn' END AS kind,
  greatest(c.reltuples, 0)::bigint AS n, true AS estimate
FROM pg_class c WHERE c.relname IN ('place', 'postcode_civic', 'address') AND c.relkind = 'r'"""

# Places in the served scope: {scope} is scope.sql_filter on the place's LSOA (fixed region codes only).
CATEGORIES_SQL = """-- data-catalogue:place-categories
SELECT p.category, count(*)::bigint AS n FROM place p
WHERE p.category IS NOT NULL AND p.category NOT IN ('place_of_worship', 'monastery', 'religion'){scope}
GROUP BY p.category ORDER BY n DESC, p.category"""

# Branded places per (brand, category) in the served scope, read once per release and scope and matched in Python:
# an ILIKE over every branded row took ~300 ms a call on the 2.58 m places (EXPLAIN on the full local DB).
BRANDS_SQL = """-- data-catalogue:place-brands
SELECT p.tags->>'brand' AS brand, p.category, count(*)::bigint AS n FROM place p
WHERE p.tags ? 'brand' AND p.category NOT IN ('place_of_worship', 'monastery', 'religion'){scope}
GROUP BY 1, 2"""


def _cached(context: ToolContext, release_id: str, key: tuple, load: Callable[[Any], Any]) -> Any:
    def read() -> Any:
        with context.reader._connect() as connection:
            return load(connection)
    return context.reader._cached(release_id, ("data-catalogue", *key), read)


def kind_counts(context: ToolContext, release_id: str) -> dict[str, Any]:
    """Areas in the served scope by kind (exact), schools and sectors (exact), places, postcodes, homes (≈)."""
    def load(connection: Any) -> dict:
        served = scope.current()
        area_map = regions.area_regions_on(connection) or {}
        counts: dict[str, Any] = {"rgn": len(served.regions) if served.regions else len(set(area_map.values()))}
        for area_id in area_map:
            kind = area_id.split(":")[1]
            if kind in ("lsoa", "msoa", "lad") and served.admits(area_map, area_id):
                counts[kind] = counts.get(kind, 0) + 1
        sql = zones_sector.scoped(schools.scoped(COUNTS_SQL))
        if served.regions is None:
            sql += "\nUNION ALL " + ESTIMATES_SQL.split("\n", 1)[1]
        for row in connection.execute(sql):
            counts[row["kind"]] = f"≈{row['n']:,}" if row["estimate"] else row["n"]
        return counts
    return _cached(context, release_id, ("counts", *_scope_key()), load)


def _place_scope() -> str:
    return scope.current().sql_filter("p.lsoa_id")


def _scope_key() -> tuple:
    served = scope.current()
    return served.id, served.regions


def place_categories(context: ToolContext, release_id: str) -> list[list]:
    sql = CATEGORIES_SQL.replace("{scope}", _place_scope())
    return _cached(context, release_id, ("categories", *_scope_key()),
                   lambda connection: [[row["category"], row["category"].replace("_", " "), row["n"]]
                                       for row in connection.execute(sql)])


def place_brands(context: ToolContext, release_id: str) -> list[tuple[str, str, int]]:
    sql = BRANDS_SQL.replace("{scope}", _place_scope())
    return _cached(context, release_id, ("brands", *_scope_key()),
                   lambda connection: [(row["brand"], row["category"], row["n"]) for row in connection.execute(sql)])


def brand_counts(rows: list[tuple[str, str, int]], categories: list[str] | None, query: str | None) -> list[list]:
    """Brands with their place counts, most first: every brand in the matched categories, plus brands whose name
    contains the query (case-insensitive) when no category matched."""
    keys, needle = set(categories or ()), (query or "").casefold()
    totals: dict[str, int] = {}
    for brand, category, n in rows:
        if (category in keys) if keys else (bool(needle) and needle in brand.casefold()):
            totals[brand] = totals.get(brand, 0) + n
    return [[brand, n] for brand, n in sorted(totals.items(), key=lambda item: (-item[1], item[0].casefold(), item[0]))[:BRANDS]]


def describe_data(context: ToolContext, args: DescribeDataInput) -> dict:
    if args.kind == "guide":
        return _guides(args)
    if args.kind == "questions":
        return fit(wrap(guided.listing(), schema_version=SCHEMA_VERSION), BUDGET["questions"], [])
    catalogue = _catalogue(context)
    release_id = catalogue["productReleaseId"]
    kind = args.kind or "metric"
    if kind == "metric":
        if args.theme:
            return _theme(catalogue, args)
        if args.query:
            return _query(context, catalogue, args)
        return _summary(context, catalogue)
    if kind == "place":
        return _places(context, release_id, args)
    if kind == "school":
        return _schools(args)
    if kind == "custom":
        return _custom(args)
    if kind == "ranking":
        return _rankings(context, catalogue)
    return _kind(kind, args)


def _summary(context: ToolContext, catalogue: dict) -> dict:
    metrics = catalogue["metrics"]
    themes = _themes(metrics)
    census = themes.pop(CENSUS, [])
    release_id = catalogue["productReleaseId"]
    categories = place_categories(context, release_id)
    counts = kind_counts(context, release_id)
    tables = {census_table(metric) for metric in census}
    value = {
        "kinds": {kind: counts.get(kind) for kind in KINDS if counts.get(kind) is not None},
        "metrics": {"total": len(metrics), "own": len(metrics) - len(census), "census": len(census)},
        "themes": [{"theme": theme, "n": len(rows), "top": _top(rows)} for theme, rows in themes.items()],
        "census": f"{len(census)} in {len(tables)} tables, descriptive only: describe_data(theme: 'census')",
        "places": f"{sum(row[2] for row in categories):,} in {len(categories)} categories: "
                  "describe_data(kind: 'place', query: …)",
        "schools": f"{counts.get('school', 0):,} schools, {len(school_rank.list_measures()['measures'])} measures: "
                   "describe_data(kind: 'school')",
        "rankings": "saved rankings: describe_data(kind: 'ranking')",
        "guides": "how each figure is made, in the site's words: describe_data(kind: 'guide')",
        "tools": TOOLS,
    }
    body = wrap(value, schema_version=SCHEMA_VERSION,
                caveats=["Counts of places, postcodes and homes are estimates (≈).",
                         "Census metrics describe residents: readable for one area with get, never ranked."])

    def fewer_top(target: dict) -> bool:
        cut = False
        for theme in target["value"]["themes"]:
            if len(theme["top"]) > 1:
                theme["top"], cut = theme["top"][:1], True
        return cut
    return fit(body, BUDGET["summary"], [("top lists one headline metric per theme: describe_data(theme) lists all",
                                          fewer_top)])


def _paged(rows: list, budget: int, page: int, base: dict, more_args: dict) -> tuple[list, dict | None, list[int]]:
    """Rows from `page` on that fit in the budget (with `base`), and the next page's args when more are left."""
    pages: list[list] = []
    current: list = []
    for row in rows:
        if current and size({**base, "rows": [*current, row]}) > budget:
            pages.append(current)
            current = []
        current.append(row)
    if current:
        pages.append(current)
    index = min(page, max(1, len(pages))) - 1
    taken = pages[index] if pages else []
    next_ = {**more_args, "page": index + 2} if index + 1 < len(pages) else None
    return taken, next_, [index + 1, len(taken)]


def _theme(catalogue: dict, args: DescribeDataInput) -> dict:
    metrics = catalogue["metrics"]
    themes = _themes(metrics)
    theme = args.theme.lower()
    if theme not in themes:
        from .data_select import unknown_field
        raise unknown_field(theme, sorted(themes), listed_by="describe_data() lists the themes")
    rows = themes[theme]
    if theme == CENSUS and not args.query:
        tables: dict[str, list[str]] = {}
        for metric in rows:
            tables.setdefault(census_table(metric), []).append(metric["id"])
        value = {"theme": CENSUS, "tables": [{"table": table, "n": len(ids), "ex": ids[:3]} for table, ids in tables.items()],
                 "read": "get([id], sections: ['layers'], theme: 'census') or describe_data(theme: 'census', query: <table>)"}
        body = wrap(value, schema_version=SCHEMA_VERSION, sources_=sources(_releases(rows), catalogue),
                    caveats=["Census metrics describe residents: shown for one area, never ranked, filtered or compared."])
        return fit(body, BUDGET["census"], [])
    if args.query:
        rows = [metric for metric in rows if _matches(args.query, metric["id"], census_table(metric), metric["label"],
                                                       metric.get("description"))]
    defs = [metric_def(metric) for metric in rows]
    base = wrap({"theme": theme, "n": len(defs)}, schema_version=SCHEMA_VERSION)
    taken, next_, page = _paged(defs, BUDGET["theme"] - 600, args.page, base,
                                {"theme": args.theme, **({"query": args.query} if args.query else {})})
    return wrap({"theme": theme, "n": len(defs), "metrics": taken}, schema_version=SCHEMA_VERSION, page=page,
                total=len(defs), next_=next_, sources_=sources(_releases(rows), catalogue),
                caveats=["Census metrics are descriptive only."] if theme == CENSUS else ())


def _releases(metrics: list[dict]) -> list[str]:
    return [(metric.get("provenance") or {}).get("release") for metric in metrics]


def _query(context: ToolContext, catalogue: dict, args: DescribeDataInput) -> dict:
    text = args.query or ""
    scored = sorted(((score, index, metric) for index, metric in enumerate(catalogue["metrics"])
                     if (score := _matches(text, metric["id"], metric["label"], metric.get("shortLabel"),
                                           metric.get("description")))),
                    key=lambda item: (-item[0], theme_of(item[2]) == CENSUS, item[1]))
    best = [metric for _, _, metric in scored[:QUERY_MATCHES]]
    categories = [row for row in place_categories(context, catalogue["productReleaseId"]) if _matches(text, row[0], row[1])]
    paths = [section.name for section in data_sections.REGISTRY.values() if _matches(text, section.name)]
    value = compact({"metrics": [metric_def(metric, full=True) for metric in best], "more": max(0, len(scored) - len(best)),
                     "places": categories[:10], "sections": paths})
    body = wrap(value, schema_version=SCHEMA_VERSION, sources_=sources(_releases(best), catalogue))
    return fit(body, BUDGET["query"], [("fewer metric matches", lambda target: bool(
        target["value"].get("metrics") and target["value"]["metrics"].pop()))])


def _kind(kind: str, args: DescribeDataInput) -> dict:
    """An entity kind's sections: name, headline paths, and how to read every path (from the registry)."""
    sections = []
    for section in data_sections.for_kind(kind):
        if args.query and not _matches(args.query, section.name, *section.headline):
            continue
        sections.append(compact({"section": section.name, "headline": list(section.headline) or None,
                                 "descriptive": True if section.descriptive else None}))
    value = {"kind": kind, "sections": sections,
             "paths": "a path is section.key[.key…] of the section's facts; get([id], sections: [s], detail: 'full') "
                      "shows every path; layers.<metric id> reads any catalogue metric"}
    return fit(wrap(value, schema_version=SCHEMA_VERSION), BUDGET["kind"], [])


def _guides(args: DescribeDataInput) -> dict:
    """The guide's articles, before the catalogue: a list of what we explain needs no release."""
    value = {"kind": "guide", "read": data_guides.READ_HINT, "guides": data_guides.rows(args.query)}
    return fit(wrap(value, schema_version=SCHEMA_VERSION), BUDGET["guide"], [])


def _places(context: ToolContext, release_id: str, args: DescribeDataInput) -> dict:
    categories = place_categories(context, release_id)
    if args.query:
        categories = [row for row in categories if _matches(args.query, row[0], row[1])]
    keys = [row[0] for row in categories] if args.query else None
    brands = brand_counts(place_brands(context, release_id), keys, args.query) if args.query else []
    value = compact({"categories": categories[:40], "more": max(0, len(categories) - 40), "brands": brands,
                     "sections": [section.name for section in data_sections.for_kind("place")]})
    body = wrap(value, schema_version=SCHEMA_VERSION,
                caveats=["Places from OpenStreetMap and other open sources (ODbL): get_places lists them; "
                         "places of worship are not listed."])
    return fit(body, BUDGET["place"], [("categories cut to 15", lambda target: _cut_list(target["value"], "categories", 15))])


def _cut_list(value: dict, key: str, keep: int) -> bool:
    if len(value.get(key) or []) <= keep:
        return False
    value[key] = value[key][:keep]
    return True


def _schools(args: DescribeDataInput) -> dict:
    measures = school_rank.list_measures()
    rows = [compact({"id": m["id"], "label": m["label"], "unit": m["unit"], "better": "low" if m["defaultDirection"]
                     in ("asc", "low", "lower") else "high", "rankable": None if m["rankable"] else False})
            for m in measures["measures"]
            if not args.query or _matches(args.query, m["id"], m["label"], m.get("description"))]
    value = {"measures": rows, "phases": ["primary", "secondary"], "pools": measures["pools"],
             "filters": ["phase", "ofsted", "measure", "near"],
             "sections": [section.name for section in data_sections.for_kind("school")]}
    return fit(wrap(value, schema_version=SCHEMA_VERSION, withheld=measures["withheld"]), BUDGET["school"], [])


def _custom(args: DescribeDataInput) -> dict:
    data = custom_criteria.presets()
    rows = [{"id": preset["criterion"]["id"], "label": preset["criterion"]["label"]} for preset in data["presets"]
            if not args.query or _matches(args.query, preset["criterion"]["id"], preset["criterion"]["label"])]
    value = {"presets": rows, "read": "query(saved: 'custom:<id>') or find_areas(custom: [<id>])"}
    return fit(wrap(value, schema_version=SCHEMA_VERSION, caveats=data["caveats"]), BUDGET["custom"], [])


def _rankings(context: ToolContext, catalogue: dict) -> dict:
    if RANKINGS_PROVIDER:
        value = RANKINGS_PROVIDER[0](context)
    else:
        ranked = [metric["id"] for metric in catalogue["metrics"] if better(metric) is not None]
        value = {"named": f"metric:<id> for {len(ranked)} ranked metrics, custom:<preset> for "
                          f"{len(custom_criteria.presets()['presets'])} presets",
                 "read": "query(saved: 'metric:crime')"}
    return fit(wrap(value, schema_version=SCHEMA_VERSION), BUDGET["ranking"], [])

