"""query's grammar compiled to parameterised SQL (docs/architecture/mcp-data-api.md §7.5-7.6).

A `Plan` holds what data_query resolved and checked (metric columns, scope, filters, sort, page); `compile_plan`
turns it into one statement. Every piece of SQL text comes from this module (column names are m0, m1... built from
list positions); every value from the request is a %(name)s parameter, so request text never reaches the SQL
string. `run` executes it read-only under an 8 s statement timeout.

The statement, finest to widest:

    rel      the served release's source releases
    base     carrier rows (area_geography) in the served scope and the query's scope, with their ancestors
    vals     each metric's value at its period (an ancestor's value for a coarser carrier), changes, custom values;
             a crime column also reads crime_gap (xrN: why there is no figure; xvN, the estimate or last-known
             figure where Col.gaps names it, xkN says which). mN stays the observed figure, so a stand-in never
             enters a filter, a percentile, a scope median or a group's mean; it is the row's own fact only and
             sorts after every observed figure
    ranked   percentile in scope (the stored column when the scope is what it ranks within, else percent_rank)
    stand    standing: the percentile with the better end up (100 = best)
    cand     rows passing the value, percentile, vs, change and inside filters
    fits     cand with place counts, passing the place filters (they run last)
    dw       level above the carrier: dwellings per row, the weights (an MSOA or LAD carrier sums its LSOAs')
    ranked   ... and each group's weighted mean over all its rows (aN, windows: the filters choose groups, not figures)
    offN     the publisher's figure for the whole council or region (OFFICIAL), which wins over the weighted mean
    grouped  group stats, fit counts, the best row, HAVING the group filters
    final    total (count(*) OVER ()) and competition ranks on the sort key; ties break on id
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from psycopg import sql

from .data_envelope import DataError

LEVELS = ("lsoa", "msoa", "lad", "rgn")  # finest first
CARRIERS = ("lsoa", "msoa", "lad")
TIMEOUT_MS = 8000
MAX_PLACE_CANDIDATES = 5000
MIN_PLACE_CONFIDENCE = 0.6  # as the map tiles
# "value" is a group's own figure (official, else the weighted mean of all its rows); the others are stats of the rows
# passing the filters.
STATS = ("value", "median", "mean", "p25", "p75", "best10", "count", "fit_share")
VALUE_STATS = ("value", "median", "mean", "p25", "p75")
# A group's weighted mean weighs each row by the metric's own denominator where its sample_count gives one, else by
# the row's dwellings: the VOA stock's count on this metric's rows (summed up to an MSOA or LAD carrier).
DWELLINGS_METRIC = "council-tax-band-mean"
# metric: (what the weight is, its SQL on the metric's row v{i}).
OWN_WEIGHT = {
    "broadband-gigabit": ("residential premises", "v{i}.sample_count::float8"),  # Ofcom's premises behind the share
    # crimes per 1,000 residents with the crimes as sample_count: residents = crimes / rate, so the group's figure is
    # its crimes per resident (a council's own row), not a dwellings proxy (Westminster 460.6 against 346.1)
    "crime": ("residents", "v{i}.sample_count::float8 * 1000 / nullif(v{i}.value, 0)"),
}
DWELLINGS = "dwellings"
HPI_SOURCE = "HM Land Registry UK House Price Index"
PIPR_SOURCE = "ONS Price Index of Private Rents"
# The publisher's figure for a whole council or region: (kind, argument, source). "stored" is the metric's own row on
# the LAD (rebuild_hpi_layers writes the LAD's index there); the others read the region's line of the source table.
OFFICIAL = {
    ("hpi-change-5y", "lad"): ("stored", None, HPI_SOURCE),
    ("hpi-change-10y", "lad"): ("stored", None, HPI_SOURCE),
    ("hpi-change-5y", "rgn"): ("hpi", 5, HPI_SOURCE),
    ("hpi-change-10y", "rgn"): ("hpi", 10, HPI_SOURCE),
    ("typical-rent", "rgn"): ("rent", "2 bedrooms", PIPR_SOURCE),
    ("typical-rent-1-bed", "rgn"): ("rent", "1 bedroom", PIPR_SOURCE),
    ("typical-rent-3-bed", "rgn"): ("rent", "3 bedrooms", PIPR_SOURCE),
    ("rent-change-1y", "rgn"): ("rent-index", 12, PIPR_SOURCE),
    ("rent-change-5y", "rgn"): ("rent-index", 60, PIPR_SOURCE),
}
LONDON = "uk:region:E12000007"
# A stand-in's crime_gap column (migration 151).
GAP_COLUMN = {"estimate": "estimate", "last-known": "last_known"}
# The base row's ancestor columns per carrier: what a coarser metric joins on, and what a level groups by.
ANCESTOR = {
    "lsoa": {"lsoa": "id", "msoa": "up1", "lad": "up2", "rgn": "rgn"},
    "msoa": {"msoa": "id", "lad": "up1", "rgn": "rgn"},
    "lad": {"lad": "id", "rgn": "rgn"},
}
# Place counts inside an area: places carry their LSOA (migration 038); coarser carriers sum their LSOAs.
_PLACE_GROUP = {
    "lsoa": ("p.lsoa_id", ""),
    "msoa": ("l.parent_id", " JOIN area_geography l ON l.id = p.lsoa_id"),
    "lad": ("m.parent_id", " JOIN area_geography l ON l.id = p.lsoa_id JOIN area_geography m ON m.id = l.parent_id"),
}
_STAT_SQL = {
    "median": "percentile_cont(0.5) WITHIN GROUP (ORDER BY f.m{i})",
    "mean": "avg(f.m{i})",
    "p25": "percentile_cont(0.25) WITHIN GROUP (ORDER BY f.m{i})",
    "p75": "percentile_cont(0.75) WITHIN GROUP (ORDER BY f.m{i})",
    "best10": "avg(f.s{i}) FILTER (WHERE f.rk{i} <= greatest(1, ceil(f.ns{i} / 10.0)))",
    "count": "count(f.m{i})",
    "standing": "avg(f.s{i})",
}
# Dwellings per carrier row: an LSOA's own, an MSOA's or LAD's summed from its LSOAs.
_DWELLINGS_UP = {
    "lsoa": ("x.geography_id", ""),
    "msoa": ("l.parent_id", " JOIN area_geography l ON l.id = x.geography_id"),
    "lad": ("m.parent_id", " JOIN area_geography l ON l.id = x.geography_id JOIN area_geography m ON m.id = l.parent_id"),
}


def weight_of(col: "Col", carrier: str) -> str:
    """What a group's weighted mean of this column weighs its rows by (said in the answer's method)."""
    if col.values is None and col.carrier == carrier and col.id in OWN_WEIGHT:
        return OWN_WEIGHT[col.id][0]
    return DWELLINGS


def official_of(col: "Col", level: str) -> tuple | None:
    """(kind, argument, source) when the publisher gives this metric's figure for a whole group at `level`."""
    return None if col.values is not None else OFFICIAL.get((col.id, level))


@dataclass(frozen=True)
class Col:
    """One metric column. `values` (ids, numbers) carries a pseudo metric (custom:, lens:) as array parameters."""
    id: str
    carrier: str
    period: str | None
    better: str | None  # "higher" | "lower" | None (neutral)
    values: tuple[tuple[str, ...], tuple[float | None, ...]] | None = None
    # A metric with crime_gap rows (crime): None reads no gaps; else the stand-ins served ("estimate", "last-known").
    gaps: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Change:
    col: int
    years: int
    period: str  # the earlier month, YYYY-MM
    unit: str = "abs"  # abs | pct


@dataclass(frozen=True)
class Places:
    category: str | None
    brand: str | None
    within_m: int | None = None
    categories: tuple[str, ...] = ()  # a brand's categories (data_places.brand_categories): the category index


@dataclass
class Plan:
    release: str
    carrier: str
    level: str
    cols: list[Col]
    sort: dict  # {"kind": metric|stat|deviation|standing, "col" | "cols", "stat"?, "desc": bool}
    changes: list[Change] = field(default_factory=list)
    places: list[Places] = field(default_factory=list)
    # [{"kind": value|pct|vs|change|places|in|not_in, ...}] (data_query._filters normalises them)
    filters: list[dict] = field(default_factory=list)
    group_filters: list[dict] = field(default_factory=list)  # [{"stat", "col" (or None), "min", "max"}]
    group_stats: list[tuple[str, int | None]] = field(default_factory=list)  # the (stat, col) pairs answered
    served_regions: tuple[str, ...] | None = None  # stored region ids the service covers; None = all of England
    scope_regions: tuple[str, ...] | None = None
    scope_ids: tuple[str, ...] | None = None  # stored area ids: rows inside any of them
    pct_source: str | None = None  # "region" | "country": the stored percentile ranks within the scope
    limit: int = 10
    offset: int = 0

    @property
    def grouped(self) -> bool:
        return LEVELS.index(self.level) > LEVELS.index(self.carrier)

    @property
    def group_column(self) -> str:
        return ANCESTOR[self.carrier][self.level]


class _Builder:
    def __init__(self, plan: Plan, weighted: bool = False):
        self.plan = plan
        self.weights = weighted and plan.grouped  # a page of groups: their own figures need each row's weight
        self.params: dict[str, Any] = {"release": plan.release, "carrier": plan.carrier}

    def param(self, name: str, value: Any) -> str:
        self.params[name] = value
        return f"%({name})s"

    # --- rows -------------------------------------------------------------------------------------------------
    def base(self) -> str:
        plan, where = self.plan, ""
        if plan.served_regions is not None:
            where += f" AND g.region_id = ANY({self.param('served', list(plan.served_regions))}::text[])"
        if plan.scope_regions is not None:
            where += f" AND g.region_id = ANY({self.param('scope_regions', list(plan.scope_regions))}::text[])"
        if plan.scope_ids is not None:
            ids = self.param("scope_ids", list(plan.scope_ids)) + "::text[]"
            where += (f" AND (g.id = ANY({ids}) OR g.parent_id = ANY({ids}) OR p.parent_id = ANY({ids})"
                      f" OR g.region_id = ANY({ids}))")
        return ("base AS (\n  SELECT g.id, g.parent_id AS up1, p.parent_id AS up2, g.region_id AS rgn\n"
                "  FROM area_geography g LEFT JOIN area_geography p ON p.id = g.parent_id\n"
                f"  WHERE g.kind = %(carrier)s::geography_kind{where})")

    def rows(self) -> str:
        selects, joins = ["b.*"], []
        for i, col in enumerate(self.plan.cols):
            on = f"b.{ANCESTOR[self.plan.carrier][col.carrier]}"
            if col.values is not None:
                joins.append(f"LEFT JOIN unnest({self.param(f'uid{i}', list(col.values[0]))}::text[], "
                             f"{self.param(f'uval{i}', list(col.values[1]))}::float8[]) AS v{i}(geography_id, value) "
                             f"ON v{i}.geography_id = {on}")
                selects.append(f"v{i}.value AS m{i}, NULL::int AS rp{i}, NULL::int AS cp{i}")
                continue
            joins.append(f"LEFT JOIN metric_value v{i} ON v{i}.geography_id = {on} "
                         f"AND v{i}.metric_id = {self.param(f'm{i}', col.id)} "
                         f"AND v{i}.period = to_date({self.param(f'p{i}', col.period)}, 'YYYY-MM') "
                         f"AND v{i}.source_release_id IN (SELECT source_release_id FROM rel)")
            if col.gaps is None:
                selects.append(f"v{i}.value AS m{i}, v{i}.region_percentile AS rp{i}, v{i}.country_percentile AS cp{i}")
                continue
            joins.append(f"LEFT JOIN crime_gap x{i} ON x{i}.geography_id = {on} "
                         f"AND x{i}.period = to_date(%(p{i})s, 'YYYY-MM') "
                         f"AND x{i}.source_release_id IN (SELECT source_release_id FROM rel)")
            stand_ins = [(kind, f"x{i}.{GAP_COLUMN[kind]}") for kind in col.gaps]
            kind = "".join(f" WHEN {c} IS NOT NULL THEN '{k}'" for k, c in stand_ins)
            selects.append(f"v{i}.value AS m{i}, v{i}.region_percentile AS rp{i}, v{i}.country_percentile AS cp{i}, "
                           f"x{i}.reason AS xr{i}, x{i}.force_name AS xf{i}, x{i}.missing_months AS xm{i}, "
                           f"x{i}.months_present AS xn{i}, x{i}.last_known_from AS xa{i}, x{i}.last_known_to AS xb{i}, "
                           + (f"CASE WHEN v{i}.value IS NULL THEN coalesce({', '.join(c for _, c in stand_ins)}) "
                              f"END AS xv{i}, CASE WHEN v{i}.value IS NOT NULL THEN NULL{kind} END AS xk{i}" if kind
                              else f"NULL::float8 AS xv{i}, NULL::text AS xk{i}"))
        if self.weights:
            for i, col in enumerate(self.plan.cols):
                own = weight_of(col, self.plan.carrier) != DWELLINGS
                dwellings = "dwv.sample_count::float8" if self.plan.carrier == "lsoa" else "dw.n"
                selects.append(f"{OWN_WEIGHT[col.id][1].format(i=i) if own else dwellings} AS w{i}")
            if any(weight_of(col, self.plan.carrier) == DWELLINGS for col in self.plan.cols):
                joins.append(self.dwellings_join())
        for j, change in enumerate(self.plan.changes):
            i = change.col
            joins.append(f"LEFT JOIN metric_value c{j} ON c{j}.geography_id = v{i}.geography_id "
                         f"AND c{j}.metric_id = %(m{i})s "
                         f"AND c{j}.period = to_date({self.param(f'cp{j}', change.period)}, 'YYYY-MM') "
                         f"AND c{j}.source_release_id IN (SELECT source_release_id FROM rel)")
            delta = (f"v{i}.value - c{j}.value" if change.unit == "abs"
                     else f"100 * (v{i}.value - c{j}.value) / nullif(c{j}.value, 0)")
            selects.append(f"{delta} AS d{j}")
        return "vals AS (\n  SELECT " + ", ".join(selects) + "\n  FROM base b" + "".join(f"\n  {j}" for j in joins) + ")"

    # --- a group's own figure ---------------------------------------------------------------------------------
    def dwellings_value(self) -> str:
        """The latest period of the dwellings metric in the release, as a scalar subquery."""
        metric = self.param("dwm", DWELLINGS_METRIC)
        return (f"(SELECT max(y.period) FROM metric_value y WHERE y.metric_id = {metric} "
                "AND y.source_release_id IN (SELECT source_release_id FROM rel))")

    def dwellings_join(self) -> str:
        """vals' join for the weights: an LSOA's own dwellings row (dw.n); a coarser carrier's from the dw CTE."""
        if self.plan.carrier == "lsoa":  # joined as a metric column is
            return (f"LEFT JOIN metric_value dwv ON dwv.geography_id = b.id AND dwv.metric_id = %(dwm)s "
                    f"AND dwv.period = {self.dwellings_value()} "
                    "AND dwv.source_release_id IN (SELECT source_release_id FROM rel)")
        return "LEFT JOIN dw ON dw.id = b.id"

    def dwellings(self) -> str | None:
        """dw for an MSOA or LAD carrier: its LSOAs' dwellings summed; None for LSOAs (dwellings_join reads them)."""
        if self.plan.carrier == "lsoa":
            return None
        key, joins = _DWELLINGS_UP[self.plan.carrier]
        period = self.dwellings_value()
        return (f"dw AS (SELECT {key} AS id, sum(x.sample_count)::float8 AS n FROM metric_value x{joins} "
                f"WHERE x.metric_id = %(dwm)s AND x.source_release_id IN (SELECT source_release_id FROM rel) "
                f"AND x.period = {period} GROUP BY {key})")

    def weighted(self) -> list[str]:
        """ranked's columns for each group's weighted mean of every column over all its rows, and their count."""
        over = f"OVER (PARTITION BY r.{self.plan.group_column})"
        return [f"sum(r.m{i} * r.w{i}) {over} / nullif(sum(r.w{i}) FILTER (WHERE r.m{i} IS NOT NULL) {over}, 0) "
                f"AS a{i}, count(r.m{i}) FILTER (WHERE r.w{i} IS NOT NULL) {over} AS an{i}"
                for i in range(len(self.plan.cols))]

    def official(self, i: int) -> str | None:
        """offN: the publisher's figure for each group of column i (OFFICIAL), or None when there is none."""
        found = official_of(self.plan.cols[i], self.plan.level)
        if found is None:
            return None
        kind, argument, _ = found
        rel = "IN (SELECT source_release_id FROM rel)"
        at = f"to_date(%(p{i})s, 'YYYY-MM')"
        if kind == "stored":
            body = (f"SELECT o.geography_id AS id, o.value FROM metric_value o WHERE o.metric_id = %(m{i})s "
                    f"AND o.period = {at} AND o.source_release_id {rel} "
                    f"AND o.geography_id IN (SELECT b.{self.plan.group_column} FROM base b)")
        elif kind == "hpi":
            # On the unrounded average prices, as the area card's regionChange: the file's index has one decimal.
            years = self.param(f"oy{i}", argument)
            body = ("SELECT 'uk:region:' || c.borough AS id, "
                    "round((100 * (c.average_price::float8 / p.average_price - 1))::numeric, 1)::float8 "
                    "AS value FROM borough_hpi c JOIN borough_hpi p ON p.borough = c.borough AND p.property_type = 'all' "
                    f"AND p.month = (c.month - make_interval(years => {years}))::date "
                    f"WHERE c.property_type = 'all' AND left(c.borough, 3) = 'E12' AND c.month = {at} "
                    f"AND c.source_release_id {rel}")
        elif kind == "rent":
            bedrooms = self.param(f"ob{i}", argument)
            body = ("SELECT 'uk:region:' || r.area_code AS id, r.monthly_rent::float8 AS value FROM borough_rent r "
                    f"WHERE left(r.area_code, 3) = 'E12' AND r.bedrooms = {bedrooms} AND r.period = {at} "
                    f"AND r.source_release_id {rel}")
        else:  # rent-index: the change in the region's all-homes index over `argument` months
            months = self.param(f"om{i}", argument)
            body = ("SELECT 'uk:region:' || c.borough AS id, round((100 * (c.index / p.index - 1))::numeric, 1)::float8 "
                    "AS value FROM borough_rent_series c JOIN borough_rent_series p ON p.borough = c.borough "
                    f"AND p.category = 'all' AND p.month = (c.month - make_interval(months => {months}))::date "
                    f"WHERE c.category = 'all' AND left(c.borough, 3) = 'E12' AND c.month = {at} "
                    f"AND c.source_release_id {rel}")
        return f"off{i} AS ({body})"

    def ranked(self) -> str:
        parts = ["r.*"]
        for i, col in enumerate(self.plan.cols):
            stored = {"region": f"r.rp{i}", "country": f"r.cp{i}"}.get(self.plan.pct_source or "")
            if stored is None or col.values is not None or col.carrier != self.plan.carrier:
                stored = f"round(100 * percent_rank() OVER (PARTITION BY r.m{i} IS NULL ORDER BY r.m{i}))::int"
            parts.append(f"CASE WHEN r.m{i} IS NOT NULL THEN {stored} END AS q{i}")
        if self.plan.grouped:
            parts.append(f"count(*) OVER (PARTITION BY r.{self.plan.group_column}) AS grp_n")
        if self.weights:
            parts += self.weighted()
        stand = ["k.*"] + [f"{'100 - k.q' if col.better == 'lower' else 'k.q'}{i} AS s{i}"
                           for i, col in enumerate(self.plan.cols)]
        return ("ranked AS (SELECT " + ", ".join(parts) + " FROM vals r),\n"
                "stand AS (SELECT " + ", ".join(stand) + " FROM ranked k)")

    def ref(self, i: int, ref: str) -> str:
        """The scope's, London's or England's median of metric column i, as a scalar subquery."""
        if ref == "scope":
            return f"(SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY x.m{i}) FROM vals x)"
        col = self.plan.cols[i]
        if col.values is not None:
            raise DataError("unsupported", metric=col.id, ref=ref, hint="a custom value compares with ref: 'scope'")
        region = f" AND xg.region_id = {self.param('london', LONDON)}" if ref == "london" else ""
        return ("(SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY x.value) FROM metric_value x "
                "JOIN area_geography xg ON xg.id = x.geography_id "
                f"WHERE x.metric_id = %(m{i})s AND x.period = to_date(%(p{i})s, 'YYYY-MM') "
                f"AND xg.kind = {self.param(f'k{i}', col.carrier)}::geography_kind "
                f"AND x.source_release_id IN (SELECT source_release_id FROM rel){region})")

    def bounds(self, expr: str, name: str, low: Any, high: Any) -> list[str]:
        out = []
        if low is not None:
            out.append(f"{expr} >= {self.param(name + 'a', low)}")
        if high is not None:
            out.append(f"{expr} <= {self.param(name + 'b', high)}")
        return out or [f"{expr} IS NOT NULL"]

    def candidates(self) -> str:
        where = []
        for n, item in enumerate(self.plan.filters):
            kind = item["kind"]
            if kind == "value":
                where += self.bounds(f"t.m{item['col']}", f"f{n}", item.get("min"), item.get("max"))
            elif kind == "pct":
                where += self.bounds(f"t.q{item['col']}", f"f{n}", item.get("pct_min"), item.get("pct_max"))
            elif kind == "change":
                where += self.bounds(f"t.d{item['change']}", f"f{n}", item.get("min"), item.get("max"))
            elif kind == "vs":
                by = self.param(f"f{n}by", float(item.get("by") or 0))
                ref = self.ref(item["col"], item.get("ref") or "scope")
                where.append(f"t.m{item['col']} > {ref} + {by}" if item["vs"] == "above"
                             else f"t.m{item['col']} < {ref} - {by}")
            elif kind in ("in", "not_in"):
                ids = self.param(f"f{n}ids", list(item["ids"])) + "::text[]"
                inside = f"(t.id = ANY({ids}) OR t.up1 = ANY({ids}) OR t.up2 = ANY({ids}) OR t.rgn = ANY({ids}))"
                where.append(inside if kind == "in" else f"NOT coalesce({inside}, false)")
        return "cand AS (SELECT * FROM stand t WHERE " + (" AND ".join(where) or "true") + ")"

    def place_counts(self) -> tuple[list[str], str, list[str]]:
        """(CTEs, the fits select's joins, the place filter conditions)."""
        ctes, joins, selects, where, counts = [], [], ["c.*"], [], []
        for k, spec in enumerate(self.plan.places):
            match = f"p.confidence >= {MIN_PLACE_CONFIDENCE}"
            if spec.category is not None:
                match += f" AND p.category = {self.param(f'pc{k}', spec.category)}"
            elif spec.categories:  # a brand alone reads its categories' rows, not every place's tags
                match += f" AND p.category = ANY({self.param(f'pk{k}', list(spec.categories))}::text[])"
            if spec.brand is not None:
                match += f" AND lower(p.tags->>'brand') = lower({self.param(f'pb{k}', spec.brand)})"
            if spec.within_m is None:
                key, extra = _PLACE_GROUP[self.plan.carrier]
                ctes.append(f"pl{k} AS (SELECT {key} AS id, count(*) AS n FROM place p{extra} WHERE {match} "
                            f"GROUP BY {key})")
                joins.append(f"LEFT JOIN pl{k} ON pl{k}.id = c.id")
                counts.append(f"coalesce(pl{k}.n, 0)")
            else:
                joins.append(f"LEFT JOIN LATERAL (SELECT count(*) AS n FROM place p WHERE {match} AND ST_DWithin("
                             "p.location::geography, (SELECT ST_PointOnSurface(a.geometry)::geography "
                             f"FROM area_geography a WHERE a.id = c.id), {self.param(f'pw{k}', spec.within_m)})) "
                             f"w{k} ON true")
                counts.append(f"w{k}.n")
        selects += [f"{count} AS n{k}" for k, count in enumerate(counts)]
        for n, item in enumerate(self.plan.filters):
            if item["kind"] == "places":
                # The count's expression, not its alias: a WHERE cannot name the select list.
                where += self.bounds(counts[item["places"]], f"f{n}", item.get("min"), item.get("max"))
        return ctes, "SELECT " + ", ".join(selects) + " FROM cand c" + "".join(f" {j}" for j in joins), where

    # --- sort keys --------------------------------------------------------------------------------------------
    def row_key(self, prefix: str = "f") -> str:
        sort = self.plan.sort
        if sort["kind"] == "standing":
            return "(" + " + ".join(f"coalesce({prefix}.s{i}, 50)" for i in sort["cols"]) + f") / {len(sort['cols'])}.0"
        col = sort["col"] if sort.get("col") is not None else sort.get("row_col", 0)  # count, fit_share: a metric
        if sort["kind"] == "deviation":
            return f"({prefix}.m{col} - {self.ref(col, 'scope')})"
        if sort.get("stat") == "best10":
            return f"{prefix}.s{col}"
        return f"{prefix}.m{col}"

    def group_index(self, stat: str, col: int | None) -> int:
        stats = self.plan.group_stats
        if (stat, col) not in stats:
            stats.append((stat, col))
        return stats.index((stat, col))

    def group_key(self) -> str:
        sort = self.plan.sort
        if sort["kind"] == "standing":
            parts = [f"x.g{self.group_index('standing', i)}" for i in sort["cols"]]
            return "(" + " + ".join(f"coalesce({part}, 50)" for part in parts) + f") / {len(parts)}.0"
        median = f"x.g{self.group_index(sort.get('stat') or 'value', sort.get('col'))}"
        if sort["kind"] == "deviation":
            return f"({median} - {self.ref(sort['col'], 'scope')})"
        return median

    def stat_sql(self, stat: str, col: int | None) -> str:
        if stat == "value":
            if official_of(self.plan.cols[col], self.plan.level) is not None:
                return f"max(coalesce(o{col}.value, f.a{col}))"
            return f"max(f.a{col})"
        if stat == "fit_share":
            return "count(*)::float8 / nullif(max(f.grp_n), 0)"
        if stat == "count" and col is None:
            return "count(*)"
        return _STAT_SQL[stat].format(i=col)


def compile_plan(plan: Plan, mode: str = "page", exclude_groups: tuple[str, ...] = ()) -> tuple[sql.Composed, dict]:
    """The statement for `mode`: "page" (the rows or groups of one page), "count" (the candidates before the place
    filters, for the too-broad check) or "standouts" (≤ 3 carrier rows, one per group, outside `exclude_groups`)."""
    b = _Builder(plan, weighted=mode == "page")
    ctes = ["rel AS (SELECT source_release_id FROM product_release_member WHERE release_id = %(release)s)",
            b.base(), b.rows(), b.ranked(), b.candidates()]
    if b.weights and any(weight_of(col, plan.carrier) == DWELLINGS for col in plan.cols) and b.dwellings():
        ctes.insert(2, b.dwellings())
    if mode == "count":
        return _statement("count", ctes, "SELECT count(*) AS n FROM cand"), b.params
    place_ctes, fits_select, place_where = b.place_counts()
    ctes[1:1] = place_ctes
    ctes.append("fits AS (" + fits_select + (" WHERE " + " AND ".join(place_where) if place_where else "") + ")")
    direction = "DESC" if plan.sort["desc"] else "ASC"
    if mode == "standouts":
        grp, key = plan.group_column, b.row_key()
        body = (f"SELECT id, grp FROM (SELECT DISTINCT ON (f.{grp}) f.id, f.{grp} AS grp, {key} AS k FROM fits f "
                f"WHERE {key} IS NOT NULL AND NOT (f.{grp} = ANY({b.param('exclude', list(exclude_groups))}::text[])) "
                f"ORDER BY f.{grp}, {key} {direction}, f.id) s ORDER BY k {direction}, id LIMIT 3")
        return _statement("standouts", ctes, body), b.params
    paging = f"ORDER BY rnk, id LIMIT {b.param('limit', plan.limit)} OFFSET {b.param('offset', plan.offset)}"
    if not plan.grouped:
        key = b.row_key()
        keep, order = f"{key} IS NOT NULL", f"{key} {direction}"
        sort_col = plan.sort.get("col") if plan.sort["kind"] == "metric" else None
        if sort_col is not None and plan.cols[sort_col].gaps is not None:
            # A force's gap: the row with its reason, after every observed figure, its stand-in (if any) first.
            keep = f"({key} IS NOT NULL OR f.xr{sort_col} IS NOT NULL)"
            order = f"{key} {direction} NULLS LAST, f.xv{sort_col} {direction} NULLS LAST"
        ctes.append(f"final AS (SELECT f.*, count(*) OVER () AS total, rank() OVER (ORDER BY {order}) "
                    f"AS rnk FROM fits f WHERE {keep})")
        return _statement("rows", ctes, f"SELECT * FROM final {paging}"), b.params
    key = b.group_key()
    for item in plan.group_filters:
        b.group_index(item["stat"], item.get("col"))
    best10 = sorted({col for stat, col in plan.group_stats if stat == "best10"}
                    | ({plan.sort["col"]} if plan.sort.get("stat") == "best10" else set()))
    windows = "".join(f", row_number() OVER (PARTITION BY f.{plan.group_column} ORDER BY f.s{i} DESC NULLS LAST, f.id)"
                      f" AS rk{i}, count(f.s{i}) OVER (PARTITION BY f.{plan.group_column}) AS ns{i}" for i in best10)
    ctes.append(f"fr AS (SELECT f.*{windows} FROM fits f)")
    offs = [i for i in range(len(plan.cols)) if official_of(plan.cols[i], plan.level) is not None]
    ctes += [b.official(i) for i in offs]
    stats = [f"{b.stat_sql(stat, col)} AS g{n}" for n, (stat, col) in enumerate(plan.group_stats)]
    for n, (stat, col) in enumerate(plan.group_stats):
        if stat == "value":  # how the figure was made: official, else over how many rows
            stats.append(f"max(f.an{col}) AS gn{n}")
            stats.append(f"bool_or(o{col}.value IS NOT NULL) AS go{n}" if col in offs else f"false AS go{n}")
    joins = "".join(
        f" LEFT JOIN off{i} o{i} ON o{i}.id = f.{plan.group_column}" for i in offs)
    having = []
    for n, item in enumerate(plan.group_filters):
        having += b.bounds(b.stat_sql(item["stat"], item.get("col")), f"h{n}", item.get("min"), item.get("max"))
    row_key = b.row_key()
    ctes.append(f"grouped AS (SELECT f.{plan.group_column} AS id, count(*) AS fit, max(f.grp_n) AS grp_n, "
                + "".join(f"{stat}, " for stat in stats)
                + f"(array_agg(f.id ORDER BY {row_key} {direction} NULLS LAST, f.id))[1] AS best "
                f"FROM fr f{joins} WHERE f.{plan.group_column} IS NOT NULL GROUP BY f.{plan.group_column}"
                + (" HAVING " + " AND ".join(having) if having else "") + ")")
    ratings = "".join(f", CASE WHEN x.g{n} IS NOT NULL THEN round(100 * percent_rank() OVER "
                      f"(PARTITION BY x.g{n} IS NULL ORDER BY x.g{n}))::int END AS gq{n}"
                      for n, (stat, _) in enumerate(plan.group_stats) if stat in VALUE_STATS)
    ctes.append(f"final AS (SELECT x.*{ratings}, count(*) OVER () AS total, rank() OVER (ORDER BY {key} {direction}) "
                f"AS rnk FROM grouped x WHERE {key} IS NOT NULL)")
    return _statement("groups", ctes, f"SELECT * FROM final {paging}"), b.params


def _statement(name: str, ctes: list[str], body: str) -> sql.Composed:
    return sql.SQL(f"-- data-query:{name}\nWITH " + ",\n".join(ctes) + "\n" + body).format()


def timed_out(error: BaseException) -> bool:
    """A statement cancelled by statement_timeout (psycopg QueryCanceled, SQLSTATE 57014)."""
    return getattr(error, "sqlstate", None) == "57014" or type(error).__name__ == "QueryCanceled"


def begin_read_only(connection: Any, timeout_ms: int = TIMEOUT_MS) -> None:
    """The connection's transaction as read-only with its own statement timeout: call first on a fresh connection."""
    connection.execute("SET TRANSACTION READ ONLY")
    connection.execute(f"SET LOCAL statement_timeout = {int(timeout_ms)}")


def run(connection: Any, statement: Any, params: dict, timeout_ms: int = TIMEOUT_MS) -> list[dict]:
    """The statement's rows; a statement timeout is the `timeout` error, with a hint to narrow the query."""
    try:
        return [dict(row) for row in connection.execute(statement, params)]
    except Exception as error:
        if timed_out(error):
            raise DataError("timeout", ms=timeout_ms,
                            hint="narrow the scope, use a coarser level, or drop a place filter") from error
        raise
