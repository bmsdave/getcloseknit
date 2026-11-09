import contextlib
import copy
import datetime
import json
import logging
import os
import threading
from collections import OrderedDict
from typing import Any, Callable, Iterator, Mapping

from . import answer_cache, feature_flags, kinds, personal_places, quick_criteria, regions, release_store, school_filter
from .scope import Scope, current as current_scope
from .privacy import analytics_event

logger = logging.getLogger(__name__)


EVIDENCE_SQL = """
SELECT combined.geography_id, geography.name, combined.factor_id,
  combined.raw_value, combined.utility,
  combined.unit, combined.carrier_geography_id,
  combined.quality::text AS quality,
  combined.source_release_id, active.release_id AS product_release_id
FROM active_product_release active, (
  SELECT fu.geography_id, fu.factor_id, fu.raw_value, fu.utility,
    fu.unit, fu.carrier_geography_id, fu.quality, fu.source_release_id,
    fu.period
  FROM product_release_member member
  JOIN factor_utility fu ON fu.source_release_id = member.source_release_id
  WHERE member.release_id = (SELECT release_id FROM active_product_release)
  UNION ALL
  SELECT mv.geography_id, 'deprivation', mv.value, mv.region_percentile,
    'decile', mv.geography_id, mv.quality, mv.source_release_id,
    mv.period
  FROM product_release_member member
  JOIN metric_value mv ON mv.source_release_id = member.source_release_id
  WHERE member.release_id = (SELECT release_id FROM active_product_release)
    AND mv.metric_id = 'deprivation' AND mv.value IS NOT NULL
    AND mv.region_percentile IS NOT NULL
  UNION ALL
  SELECT mv.geography_id, 'social-renting', mv.value, mv.region_percentile,
    '%%', mv.geography_id, mv.quality, mv.source_release_id,
    mv.period
  FROM product_release_member member
  JOIN metric_value mv ON mv.source_release_id = member.source_release_id
  WHERE member.release_id = (SELECT release_id FROM active_product_release)
    AND mv.metric_id = 'social-renting' AND mv.value IS NOT NULL
    AND mv.region_percentile IS NOT NULL
  UNION ALL
  SELECT child.id, 'income', mv.value, mv.region_percentile,
    '£/year', mv.geography_id, 'fallback', mv.source_release_id,
    mv.period
  FROM product_release_member member
  JOIN metric_value mv ON mv.source_release_id = member.source_release_id
  JOIN area_geography child ON child.parent_id = mv.geography_id
  WHERE member.release_id = (SELECT release_id FROM active_product_release)
    AND mv.metric_id = 'income' AND mv.value IS NOT NULL
    AND mv.region_percentile IS NOT NULL
    AND child.kind = 'lsoa'
  UNION ALL
  SELECT mv.geography_id, 'market-level', mv.value, mv.region_percentile,
    '£/m²', mv.geography_id, mv.quality, mv.source_release_id,
    mv.period
  FROM product_release_member member
  JOIN metric_value mv ON mv.source_release_id = member.source_release_id
  WHERE member.release_id = (SELECT release_id FROM active_product_release)
    AND mv.metric_id = 'price-per-square-metre' AND mv.value IS NOT NULL
    AND mv.region_percentile IS NOT NULL
    AND mv.period = (SELECT MAX(period) FROM metric_value
      WHERE metric_id = 'price-per-square-metre')
) AS combined
JOIN area_geography geography ON geography.id = combined.geography_id
WHERE geography.kind = 'lsoa' AND combined.factor_id = ANY(%s)
ORDER BY combined.period DESC
"""
_EVIDENCE_WHERE = "WHERE geography.kind = 'lsoa' AND combined.factor_id = ANY(%s)"


def evidence_sql(served: Scope) -> str:
    """EVIDENCE_SQL for the LSOAs of the scope only, filtered in the database."""
    return EVIDENCE_SQL.replace(_EVIDENCE_WHERE, _EVIDENCE_WHERE + served.sql_filter("geography.id"))


class ReleaseActivationError(RuntimeError):
    pass


class ReleaseSnapshot:
    def __init__(self, store: "ReleaseStore", release_id: str) -> None:
        self._store = store
        self.release_id = release_id

    def fetch(self) -> list[dict]:
        return self._store._rows_for(self.release_id)

    def to_shared_link(self) -> dict:
        return {"productReleaseId": self.release_id, "rows": self.fetch()}


class ReleaseStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._staged: dict[str, dict] = {}
        self._evidence: dict[str, list[dict]] = {}
        self._active_id: str | None = None
        self._previous_id: str | None = None
        self._activations: list[dict] = []

    def stage_release(self, manifest: Mapping[str, Any]) -> str:
        _check_shape(manifest)
        with self._lock:
            if manifest["id"] in self._staged:
                raise ReleaseActivationError(f"release already staged: {manifest['id']}")
            self._staged[manifest["id"]] = copy.deepcopy(dict(manifest))
            return manifest["id"]

    def attach_evidence(self, release_id: str, rows: list[dict]) -> None:
        with self._lock:
            self._require_staged(release_id)
            self._evidence.setdefault(release_id, []).extend(copy.deepcopy(rows))

    def import_release(
        self,
        manifest: Mapping[str, Any],
        chunks: list[list[dict]],
        fail_at: int | None = None,
    ) -> str:
        _check_shape(manifest)
        staged: list[dict] = []
        for index, chunk in enumerate(chunks):
            if fail_at is not None and index == fail_at:
                raise ReleaseActivationError("import interrupted; staged rows discarded")
            staged.extend(copy.deepcopy(chunk))
        with self._lock:
            self._staged[manifest["id"]] = copy.deepcopy(dict(manifest))
            self._evidence[manifest["id"]] = staged
            return manifest["id"]

    def activate_release(self, release_id: str) -> dict:
        with self._lock:
            self._require_staged(release_id)
            _check_manifest(self._staged[release_id])
            record = {"release_id": release_id, "previous_release_id": self._active_id}
            self._previous_id = self._active_id
            self._active_id = release_id
            self._activations.append(record)
            return dict(record)

    def rollback(self) -> dict:
        with self._lock:
            if self._previous_id is None:
                raise ReleaseActivationError("no previous release to roll back to")
            record = {"release_id": self._previous_id, "previous_release_id": self._active_id}
            self._previous_id = self._active_id
            self._active_id = record["release_id"]
            self._activations.append(record)
            return dict(record)

    def begin_read(self) -> ReleaseSnapshot:
        with self._lock:
            if self._active_id is None:
                raise ReleaseActivationError("no active release")
            return ReleaseSnapshot(self, self._active_id)

    def read_release(self, release_id: str) -> ReleaseSnapshot:
        with self._lock:
            self._require_staged(release_id)
            return ReleaseSnapshot(self, release_id)

    def active_release_id(self) -> str | None:
        with self._lock:
            return self._active_id

    def activation_log(self) -> list[dict]:
        with self._lock:
            return [dict(record) for record in self._activations]

    def _require_staged(self, release_id: str) -> None:
        if release_id not in self._staged:
            raise ReleaseActivationError(f"release is not staged: {release_id}")

    def _rows_for(self, release_id: str) -> list[dict]:
        with self._lock:
            if release_id not in self._staged:
                raise ReleaseActivationError(f"release is not staged: {release_id}")
            return copy.deepcopy(self._evidence.get(release_id, []))


def _check_shape(manifest: Mapping[str, Any]) -> None:
    for field in ("id", "members", "validationStatus"):
        if field not in manifest:
            raise ReleaseActivationError(f"release manifest missing: {field}")
    if not manifest["members"]:
        raise ReleaseActivationError("release manifest members must be non-empty")


def _check_manifest(manifest: Mapping[str, Any]) -> None:
    _check_shape(manifest)
    for member in manifest["members"]:
        if member.get("validationStatus") != "passed":
            raise ReleaseActivationError("release member validation status must be passed")
    if manifest["validationStatus"] != "passed":
        raise ReleaseActivationError("release validation status must be passed")


_TITLES: dict[str, dict[str, str]] = {}


def area_titles() -> dict[str, str]:
    """Friendly titles ("Gillespie Road · N5") for every labelled area, read once per product release.
    Empty when the labels table is missing or the database is unavailable: titles are an extra."""
    try:
        with _pool().connection() as connection:
            release = list(connection.execute("SELECT release_id FROM active_product_release"))
            key = release[0]["release_id"] if release else ""
            if key not in _TITLES:
                from .evidence import friendly_title
                _TITLES.clear()
                _TITLES[key] = {row["geography_id"]: title for row in connection.execute(
                    "SELECT geography_id, friendly_name, postcode_district FROM area_label")
                    if (title := friendly_title(row["friendly_name"], row["postcode_district"]))}
            return _TITLES[key]
    except Exception:  # noqa: BLE001 - titles never block a match
        return {}


def match_sources(profile: Mapping[str, Any]) -> dict:
    """What a profile's criteria read (v1 or v2, through match_model.specs): the factor rows (EVIDENCE_SQL and
    quick criteria), places, own criteria, layer ranges, and whether the budget is one of them."""
    from . import match_model

    v2 = match_model.as_v2(profile)
    sources = {"factors": [], "places": [], "custom": [], "ranges": [], "budget": False}
    for spec in match_model.specs(v2):
        item = spec["item"]
        if spec["kind"] == "budget":
            sources["budget"] = True
        elif spec["kind"] == "commute":
            sources["factors"].append("commute")
        elif spec["kind"] == "place":
            place = {key: value for key, value in item.items() if key not in ("kind", "softMinutes")}
            sources["places"].append({**place, "weight": 0, "must": bool(item.get("must"))})
        elif spec["kind"] == "custom":
            sources["custom"].append({"criterion": item["criterion"], "weight": 1, "direction": item["direction"]})
        elif spec["kind"] == "range" and spec["source"] == spec["id"] and spec["id"].startswith("range:"):
            sources["ranges"].append({"layer": item["layer"]})
        elif spec["kind"] == "range":
            sources["factors"].append(spec["source"])
    return sources


# Every area's rows of one My match factor or range layer (and the budget's ballpark or rent rows) are the same
# for every request of a release and scope: built once per release into release_artifact (by the first request
# that asks) and held by each worker as tuples (an England table ~7 MB; as dicts it was 22 MB), MATCH_INPUTS_HELD
# tables at most, least recently used dropped. A request then reads only its own places and criteria from the
# database (England: ~0.5 s locally, ~3.5 s on prod, of reading every area's rows) and makes the dicts afresh.
MATCH_INPUTS_HELD = 24
_match_inputs: "OrderedDict[tuple, tuple[tuple[str, ...], list[tuple]]]" = OrderedDict()
_match_inputs_lock = threading.Lock()


def _table(rows: Any) -> tuple[tuple[str, ...], list[tuple]]:
    """Rows as (columns, value tuples); repeated strings (factor, unit, quality, release ids) held once."""
    rows = [dict(row) for row in rows]
    columns = tuple(rows[0]) if rows else ()
    if any(tuple(row) != columns for row in rows):
        raise ValueError("match input rows must share their columns")
    strings: dict[str, str] = {}
    return columns, [tuple(strings.setdefault(value, value) if isinstance(value, str) else value
                           for value in row.values()) for row in rows]


def match_input(connection: Any, release_id: str | None, kind: str, name: str, served: Scope,
                load: Callable[[], Any]) -> list[dict]:
    """The rows `load` reads for (kind, name) in the scope, kept per release; read afresh without a release."""
    if not release_id:
        return [dict(row) for row in load()]
    key = ("match-input", kind, name, served.id, served.regions)
    with _match_inputs_lock:
        table = _match_inputs.get((release_id, *key))
        if table is not None:
            _match_inputs.move_to_end((release_id, *key))
    if table is None:
        table = release_store.cached(connection, release_id, key, lambda: _table(load()))
        with _match_inputs_lock:
            _match_inputs[(release_id, *key)] = table
            while len(_match_inputs) > MATCH_INPUTS_HELD:
                _match_inputs.popitem(last=False)
    columns, values = table
    return [dict(zip(columns, row)) for row in values]


def forget_match_inputs() -> None:
    """Tests: drop every held table."""
    with _match_inputs_lock:
        _match_inputs.clear()
    with _match_inputs_lock:
        _fact_values.clear()
    with _type_levels_lock:
        _type_levels.clear()


# find_areas' facts (area_levels): every LSOA's value of a map layer, as {lsoa: value}, built from the same release
# table a range criterion reads (match_input's key) but held apart, so facts never push a household's criteria out of
# _match_inputs. FACT_VALUES_HELD layers at most, least recently used dropped.
FACT_VALUES_HELD = 20
_fact_values: "OrderedDict[tuple, dict]" = OrderedDict()


def load_fact_values(layers: list[str], served: Scope | None = None) -> dict[str, dict]:
    """{layer: {"values": {lsoa: value}, "level": the carrier's kind, "unit", "release"}} for the scope's LSOAs; a
    layer with no rows is left out. Nothing is stored for analytics (the household's own profile already was)."""
    scope = served or current_scope()
    out: dict[str, dict] = {}
    with _pool().connection() as connection:
        active = list(connection.execute("SELECT release_id FROM active_product_release"))
        release_id = active[0]["release_id"] if active else None
        for layer in layers:
            if layer in feature_flags.hidden_metrics():  # checked per call: the held values outlive a flag-on call
                continue
            key = (release_id, layer, scope.id, scope.regions)
            with _match_inputs_lock:
                held = _fact_values.get(key)
                if held is not None:
                    _fact_values.move_to_end(key)
            if held is None:
                def load(layer=layer) -> Any:
                    return range_rows(connection, [{"layer": layer}], scope)
                columns, values = release_store.cached(
                    connection, release_id, ("match-input", "range", layer, scope.id, scope.regions),
                    lambda: _table(load())) if release_id else _table(load())
                rows = [dict(zip(columns, row)) for row in values[:1]]
                index = {name: position for position, name in enumerate(columns)}
                held = {"values": {row[index["geography_id"]]: row[index["raw_value"]] for row in values
                                   if row[index["raw_value"]] is not None},
                        "level": kinds.kind_of(rows[0].get("carrier_geography_id") or "") if rows else None,
                        "unit": rows[0].get("unit") if rows else None,
                        "release": rows[0].get("source_release_id") if rows else None}
                with _match_inputs_lock:
                    _fact_values[key] = held
                    while len(_fact_values) > FACT_VALUES_HELD:
                        _fact_values.popitem(last=False)
            if held["values"]:
                out[layer] = held
    return out


def load_match_evidence(profile: Mapping[str, Any], served: Scope | None = None,
                        strict_shares: bool = False) -> list[dict]:
    """Every match evidence row the profile reads, for the LSOAs of the request's scope (London with
    CLOSE_KNIT_ENGLAND off; with it on the regions asked for, else all of England), filtered in the database;
    each factor's and layer's rows kept per release (match_input). strict_shares (the MCP, bound in toolspec):
    an own criterion's share on too few places has no row (custom_criteria.strict); the map keeps its value."""
    sources = match_sources(profile)
    factors = sources["factors"]
    scope = served or current_scope()
    scoped_sql = evidence_sql(scope)
    with _pool().connection() as connection:
        active = list(connection.execute("SELECT release_id FROM active_product_release"))
        release_id = active[0]["release_id"] if active else None

        def factor_rows(factor: str) -> list[dict]:
            return match_input(connection, release_id, "factor", factor, scope,
                               lambda: connection.execute(scoped_sql, ([factor],)))

        rows = [row for factor in dict.fromkeys(factors) for row in factor_rows(factor)]
        if sources["places"] and release_id:
            rows += personal_places.place_rows(connection, release_id, sources["places"], scope)
        if sources["custom"] and release_id:
            from . import custom_criteria
            rows += custom_criteria.rows(connection, release_id, sources["custom"], scope, strict_shares)
        for item in sources["ranges"]:
            rows += match_input(connection, release_id, "range", item["layer"], scope,
                                lambda item=item: range_rows(connection, [item], scope))
        if any(factor in quick_criteria.QUICK_FACTORS for factor in factors):
            rows += quick_criteria.match_rows(connection, release_id or "", factors, scope)
        bedrooms = profile.get("bedrooms", 2)
        if sources["budget"] and profile.get("market", "buy") == "buy" \
                and not any(row["factor_id"] == "affordability" for row in rows):
            # A house or flat search fits the budget on that type's own £/m² where the MSOA has it (find_areas).
            home_type = profile.get("propertyType") if profile.get("propertyType") in TYPE_CODES else None

            def ballparks() -> list[dict]:
                levels = type_price_levels(connection, home_type, scope) if home_type else {}
                return [ballpark_price_row({**row, "raw_value": levels.get(row["geography_id"], row["raw_value"])},
                                           bedrooms) for row in factor_rows("market-level")]
            rows += match_input(connection, release_id, "ballpark", f"{bedrooms}:{home_type or 'any'}", scope, ballparks)
        if sources["budget"] and profile.get("market", "buy") == "rent":
            rows += match_input(connection, release_id, "rent", str(bedrooms), scope,
                                lambda: rent_rows(connection, bedrooms, served=scope))
        event = analytics_event(profile)
        if event:
            _store_analytics(connection, event)
    return rows


# Range criteria: every LSOA's value of a map layer at its latest period in the active release, read
# from its carrier (an MSOA or borough figure applies to each LSOA inside it), with its London
# percentile for a percentile-scale range. A layer that is not a published metric but is a My match
# factor (disorder, schools, growth outlook, EPC and leasehold shares, or noise before its map layer
# is loaded) reads that factor's rows instead (every criterion is a range on its layer).
RANGE_METRIC_SQL = """-- evidence:range-metric
SELECT m.carrier::text AS carrier, m.unit, to_char(max(v.period), 'YYYY-MM') AS period
FROM metric_definition m
JOIN metric_value v ON v.metric_id = m.id
JOIN product_release_member member ON member.source_release_id = v.source_release_id
JOIN active_product_release active ON active.release_id = member.release_id
WHERE m.id = %s
GROUP BY m.carrier, m.unit"""

RANGE_VALUES_SQL = """-- evidence:range-values
SELECT lsoa.id AS geography_id, lsoa.name, v.value AS raw_value, v.geography_id AS carrier_geography_id,
  v.quality::text AS quality, v.source_release_id, v.region_percentile AS percentile
FROM active_product_release active
JOIN product_release_member member ON member.release_id = active.release_id
JOIN metric_value v ON v.source_release_id = member.source_release_id
{carrier_join}
WHERE v.metric_id = %s AND v.period = to_date(%s, 'YYYY-MM') AND v.value IS NOT NULL"""

# Street trees have no published metric: the map draws them finer than areas, so the Street trees chip and agents
# read them per LSOA here. London only (GLA), and an LSOA with no tree data has no row, never a zero.
STREET_TREES_LAYER = "green-streets"
STREET_TREES_SQL = """-- evidence:range-street-trees
SELECT lsoa.id AS geography_id, lsoa.name, n.trees_per_hectare AS raw_value, n.geography_id AS carrier_geography_id,
  'observed' AS quality, n.source_release_ids[1] AS source_release_id, n.trees_percentile AS percentile
FROM area_nature n
JOIN area_geography lsoa ON lsoa.id = n.geography_id AND lsoa.kind = 'lsoa'
WHERE n.trees_per_hectare IS NOT NULL"""

RANGE_CARRIER_JOINS = {
    "lsoa": "JOIN area_geography lsoa ON lsoa.id = v.geography_id AND lsoa.kind = 'lsoa'",
    "msoa": "JOIN area_geography lsoa ON lsoa.parent_id = v.geography_id AND lsoa.kind = 'lsoa'",
    kinds.LAD: "JOIN area_geography msoa ON msoa.parent_id = v.geography_id AND msoa.kind = 'msoa' "
               "JOIN area_geography lsoa ON lsoa.parent_id = msoa.id AND lsoa.kind = 'lsoa'",
}


def range_rows(connection: Any, ranges: list[Mapping[str, Any]],
               scope: Scope | None = None) -> list[dict]:
    """`range:<layer>` evidence rows per LSOA (of the scope) for each range criterion: a published
    metric, a ready-made criterion (`custom:<preset id>`) counted from places, or a My match factor's own rows.
    Unknown layers add no rows."""
    scope = scope or current_scope()
    rows: list[dict] = []
    for item in ranges:
        layer = item["layer"]
        if layer.startswith("custom:"):
            rows += _preset_range_rows(connection, layer, scope)
            continue
        if layer in feature_flags.hidden_metrics():
            continue
        if layer == STREET_TREES_LAYER:
            rows += [{**row, "factor_id": f"range:{layer}", "utility": None, "unit": "trees per hectare"}
                     for row in connection.execute(STREET_TREES_SQL + scope.sql_filter("lsoa.id"))]
            continue
        metric = list(connection.execute(RANGE_METRIC_SQL, (layer,)))
        if not metric or metric[0]["carrier"] not in RANGE_CARRIER_JOINS or not metric[0]["period"]:
            rows += _factor_range_rows(connection, layer, scope)
            continue
        sql = RANGE_VALUES_SQL.format(carrier_join=RANGE_CARRIER_JOINS[metric[0]["carrier"]]) \
            + scope.sql_filter("lsoa.id")
        rows += [{**row, "factor_id": f"range:{layer}", "utility": None, "unit": metric[0]["unit"]}
                 for row in connection.execute(sql, (layer, metric[0]["period"]))]
    return rows


def _factor_range_rows(connection: Any, layer: str, scope: Scope) -> list[dict]:
    """A layer without a published metric, read from the My match factor of the same name (its stored
    utility is the London percentile of the value)."""
    from .match_model import LAYER_FACTORS

    factor = LAYER_FACTORS.get(layer)
    if factor is None:
        return []
    if factor in quick_criteria.QUICK_FACTORS:
        release = list(connection.execute("SELECT release_id FROM active_product_release"))
        found = quick_criteria.match_rows(connection, release[0]["release_id"] if release else "", [factor], scope)
    else:
        found = list(connection.execute(evidence_sql(scope), ([factor],)))
    return [{**row, "factor_id": f"range:{layer}", "percentile": row.get("utility"), "utility": None} for row in found]


def criterion_values(layer: str) -> dict:
    """Every LSOA's value of a criterion layer and its London percentile (GET /api/v1/match-criteria/{layer}):
    the histogram behind a range card when the layer has no map value pack (noise before its map layer
    is loaded, disorder, schools ...). Empty when the layer is not a criterion."""
    with _pool().connection() as connection:
        region_map = regions.area_regions_on(connection)
        rows = range_rows(connection, [{"layer": layer}])
    seen: dict[str, dict] = {}
    for row in rows:
        seen.setdefault(row["geography_id"], row)
    values = sorted(seen.values(), key=lambda row: row["geography_id"])
    if values and any(row.get("percentile") is None for row in values):
        ranks = quick_criteria.percentiles({row["geography_id"]: row["raw_value"] for row in values}, region_map)
        values = [{**row, "percentile": ranks[row["geography_id"]]} for row in values]
    return {
        "schemaVersion": "match-criterion-values.v1", "layer": layer,
        "unit": values[0].get("unit") if values else None,
        "sourceReleaseIds": sorted({row["source_release_id"] for row in values if row.get("source_release_id")}),
        "values": [{"geographyId": row["geography_id"], "value": row["raw_value"],
                    "regionPercentile": None if row.get("percentile") is None else round(float(row["percentile"]), 1)}
                   for row in values],
    }


def _preset_range_rows(connection: Any, layer: str, scope: Scope) -> list[dict]:
    from . import custom_criteria
    preset = next((entry for entry in custom_criteria.presets()["presets"]
                   if entry["criterion"]["id"] == layer.split(":", 1)[1]), None)
    release = list(connection.execute("SELECT release_id FROM active_product_release"))
    if preset is None or not release:
        return []
    rows = custom_criteria.rows(connection, release[0]["release_id"], [{"criterion": preset["criterion"]}], scope)
    return [{**row, "factor_id": f"range:{layer}", "utility": None} for row in rows]


def _wants(profile: Mapping[str, Any], factor_id: str) -> bool:
    """Whether the profile (v1 or v2) has the budget among its criteria (affordability) or reads a factor."""
    sources = match_sources(profile)
    return sources["budget"] if factor_id == "affordability" else factor_id in sources["factors"]


# No release carries purchase-price affordability per area, so it is derived the way the agent
# tools quote a ballpark: the area's latest median £/m² times a typical size for the bedrooms.
TYPICAL_FLOOR_AREA = {0: 38, 1: 50, 2: 70, 3: 90, 4: 115, 5: 140}


def ballpark_price_row(level: Mapping[str, Any], bedrooms: int) -> dict:
    price = round(level["raw_value"] * TYPICAL_FLOOR_AREA.get(bedrooms, 160), -3)
    return {**level, "factor_id": "affordability", "raw_value": price, "utility": None,
            "unit": "£ ballpark", "quality": "fallback"}


# A house or flat search (find_areas property_type): the ballpark reads that type's own £/m², from the MSOA's
# 36-month same-type medians (area_type_price, migration 020), sales-weighted over detached, semi-detached and
# terraced for a house. An MSOA with fewer than TYPE_LEVEL_MIN_SALES such sales keeps the all-types level.
TYPE_CODES = {"house": ("D", "S", "T"), "flat": ("F",), "detached": ("D",), "semi-detached": ("S",),
              "terraced": ("T",)}
TYPE_LEVEL_MIN_SALES = 10

# median_price: the MSOA's 36-month same-type median sale price (sales-weighted over a house's types), the
# second step of type_figure.
_TYPE_PRICE_SQL = """-- evidence:{marker}
SELECT lsoa.id AS geography_id, lsoa.parent_id AS msoa_id,
  sum(p.median_ppm * p.ppm_sales) / nullif(sum(p.ppm_sales), 0) AS ppm, sum(p.ppm_sales) AS sales,
  sum(p.median_price::numeric * p.sales) FILTER (WHERE p.median_price IS NOT NULL)
    / nullif(sum(p.sales) FILTER (WHERE p.median_price IS NOT NULL), 0) AS median_price,
  coalesce(sum(p.sales) FILTER (WHERE p.median_price IS NOT NULL), 0) AS price_sales,
  min(p.source_release_id) AS source_release_id
FROM area_geography lsoa
JOIN area_type_price p ON p.geography_id = lsoa.parent_id AND p.window_months = 36 AND p.years_back = 0
WHERE lsoa.kind = 'lsoa' AND p.property_type = ANY(%s) AND p.median_ppm IS NOT NULL{ids}
GROUP BY lsoa.id, lsoa.parent_id
HAVING sum(p.ppm_sales) >= %s"""
TYPE_PRICE_LEVELS_SQL = _TYPE_PRICE_SQL.format(marker="type-price-levels", ids="")
TYPE_PRICE_AREAS_SQL = _TYPE_PRICE_SQL.format(marker="type-price-areas", ids=" AND lsoa.id = ANY(%s)")


# A scope's same-type rows are the same for every call of a release and cost ~0.5 s to read locally (seconds on
# production's CPU, in every typed find_areas): held per release, type and scope, TYPE_LEVELS_HELD at most (England's
# house rows are ~20 MB), least recently used dropped. Read only: callers never change them.
TYPE_LEVELS_HELD = 4
_type_levels: "OrderedDict[tuple, dict[str, dict]]" = OrderedDict()
_type_levels_lock = threading.Lock()


def type_price_rows(connection: Any, property_type: str, served: Scope | None = None,
                    area_ids: list[str] | None = None) -> dict[str, dict]:
    """LSOA -> its MSOA's 36-month same-type row (ppm, sales, median_price, price_sales, msoa_id) for a house or
    flat type, over the served scope (held per release) or just `area_ids`; {} for any type."""
    codes = TYPE_CODES.get(property_type)
    if not codes:
        return {}
    if area_ids is not None:
        rows = connection.execute(TYPE_PRICE_AREAS_SQL, (list(codes), list(area_ids), TYPE_LEVEL_MIN_SALES))
        return {row["geography_id"]: dict(row) for row in rows if row["ppm"] is not None}
    scope = served or current_scope()
    active = list(connection.execute("SELECT release_id FROM active_product_release"))
    key = (active[0].get("release_id") if active else None, codes, scope.id, scope.regions)
    with _type_levels_lock:
        held = _type_levels.get(key)
        if held is not None:
            _type_levels.move_to_end(key)
            return held
    rows = connection.execute(scope.rows(TYPE_PRICE_LEVELS_SQL), (list(codes), TYPE_LEVEL_MIN_SALES))
    held = {row["geography_id"]: dict(row) for row in rows if row["ppm"] is not None}
    with _type_levels_lock:
        _type_levels[key] = held
        while len(_type_levels) > TYPE_LEVELS_HELD:
            _type_levels.popitem(last=False)
    return held


def type_price_levels(connection: Any, property_type: str, served: Scope | None = None) -> dict[str, float]:
    """LSOA -> its MSOA's same-type median £/m² (36 months) for a house or flat search; {} for any type."""
    return {area_id: float(row["ppm"]) for area_id, row in type_price_rows(connection, property_type, served).items()}


# One typical price per area: the latest 12-month window of HM Land Registry standard sales (area_market,
# migration 016), the area itself and then its parent (an LSOA's MSOA), the narrowest with TYPICAL_MIN_SALES sales
# of the type asked for. get_area_overview, assess_listing, get_home_prices and find_areas all quote this figure.
TYPICAL_MIN_SALES = 10
TYPICAL_WINDOW_MONTHS = 12

TYPE_MARKET_SQL = """-- evidence:type-market
WITH chain AS (
  SELECT g.id AS area_id, g.id AS geography_id, 0 AS depth FROM area_geography g WHERE g.id = ANY(%(ids)s)
  UNION ALL
  SELECT g.id, g.parent_id, 1 FROM area_geography g WHERE g.id = ANY(%(ids)s) AND g.parent_id IS NOT NULL
  UNION ALL
  SELECT g.id, p.parent_id, 2 FROM area_geography g JOIN area_geography p ON p.id = g.parent_id
  WHERE g.id = ANY(%(ids)s) AND p.parent_id IS NOT NULL
)
SELECT c.area_id, c.geography_id, c.depth, m.property_type, m.sales, m.median_price, m.p25, m.p75,
  m.ppm_sales, m.median_ppm, to_char(m.window_end, 'YYYY-MM') AS window_end, m.source_release_id
FROM chain c
JOIN area_market m ON m.geography_id = c.geography_id
WHERE m.window_end = (SELECT max(window_end) FROM area_market latest WHERE latest.geography_id = c.geography_id)
ORDER BY c.area_id, c.depth, m.property_type"""


def type_market(connection: Any, area_ids: list[str]) -> dict[str, list[dict]]:
    """area id -> the latest 12-month rows by type of the area (depth 0), its parent (depth 1) and its grandparent
    (depth 2, an LSOA's borough: only type_figure's plausibility guard reads it)."""
    out: dict[str, list[dict]] = {area_id: [] for area_id in area_ids}
    if area_ids:
        for row in connection.execute(TYPE_MARKET_SQL, {"ids": list(area_ids)}):
            out.setdefault(row["area_id"], []).append(dict(row))
    return out


def typical_price(rows: list[Mapping[str, Any]], property_type: str | None = None,
                  depths: tuple[int, ...] = (0, 1), min_sales: int = TYPICAL_MIN_SALES) -> dict | None:
    """The canonical typical price from `type_market` rows: same type when given (a house sums detached,
    semi-detached and terraced), narrowest area with TYPICAL_MIN_SALES sales; None when neither has enough."""
    codes = TYPE_CODES.get(property_type or "", ("all",))
    for depth in depths:
        found = [row for row in rows if row["depth"] == depth and row["property_type"] in codes
                 and row.get("median_price") is not None]
        sales = sum(row["sales"] for row in found)
        if sales < max(min_sales, 1):
            continue
        # One type: its median; several (a house): their medians weighted by sales.
        value = found[0]["median_price"] if len(found) == 1 else round(
            sum(row["median_price"] * row["sales"] for row in found) / sales, -3)
        return {"value": int(value), "n": sales, "windowMonths": TYPICAL_WINDOW_MONTHS,
                "geographyId": found[0]["geography_id"], "propertyType": property_type or "all",
                "windowEnd": found[0]["window_end"], "sourceVersion": found[0]["source_release_id"]}
    return None


HOUSE_TYPES = ("house", "detached", "semi-detached", "terraced")


def type_figure(rows: list[Mapping[str, Any]] | None, level36: Mapping[str, Any] | None, property_type: str,
                flat_level36: Mapping[str, Any] | None = None, plausibility_guard: bool = False) -> dict | None:
    """One price for a home type, the figure find_areas (estimatedPrice, budgetFit, the budget filter),
    get_area_overview and assess_listing all quote: the 12-month typical price (the LSOA, then its MSOA, at least
    TYPICAL_MIN_SALES sales), else the MSOA's 36-month same-type median (TYPE_LEVEL_MIN_SALES sales); None for
    neither (the caller's £/m² ballpark). A house figure below the area's flat figure steps up to the next level
    (M3: a few cheap houses never price houses below flats). plausibility_guard (the MCP, bound in toolspec): a
    step under PLAUSIBLE_SHARE of the next level's same-type median, on any number of sales, steps up too; with
    no step left the first reads plausibility low (round 3 M3: Barkingside West's £118,750 flat on 12 sales). Every
    step must also reach PLAUSIBLE_SHARE of the borough's 12-month same-type median (round 4 1a: the MSOA's own 12
    months were the odd sales)."""
    levels = [typical_price(rows or [], property_type, depths=(depth,)) for depth in (0, 1)]
    steps = [(level, dict(found, priceBasis="typical-12m")) for level, found in enumerate(levels) if found]
    if level36 and level36.get("median_price") is not None \
            and (level36.get("price_sales") or 0) >= TYPE_LEVEL_MIN_SALES:
        steps.append((2, {"value": int(round(float(level36["median_price"]), -3)), "n": int(level36["price_sales"]),
                          "windowMonths": 36, "geographyId": level36.get("msoa_id"), "propertyType": property_type,
                          "sourceVersion": level36.get("source_release_id"),
                          "priceBasis": "msoa-type-median-36m"}))
    if property_type in HOUSE_TYPES:
        flat = type_figure(rows, flat_level36, "flat", plausibility_guard=plausibility_guard)
        if flat:
            steps = [(level, step) for level, step in steps if step["value"] >= flat["value"]]
    if plausibility_guard and steps:
        # Each level's same-type median on any number of sales: the LSOA's 12 months, its MSOA's, the MSOA's 36.
        medians = [found["value"] if (found := typical_price(rows or [], property_type, (depth,), 1)) else None
                   for depth in (0, 1)] + [(level36 or {}).get("median_price")]
        borough = found["value"] if (found := typical_price(rows or [], property_type, (2,), 1)) else None
        bars = [(next((m for m in medians[level + 1:] if m is not None), None), borough) for level in range(3)]
        plausible = [step for level, step in steps
                     if all(step["value"] >= PLAUSIBLE_SHARE * float(bar) for bar in bars[level] if bar is not None)]
        return plausible[0] if plausible else {**steps[0][1], "plausibility": "low"}
    return steps[0][1] if steps else None


# type_figure's plausibility guard: a typical price under this share of the next level's same-type median is a
# handful of unusual sales (shared ownership, a lease), not the area's price.
PLAUSIBLE_SHARE = 0.5


def typical_prices(connection: Any, area_ids: list[str], property_type: str | None = None) -> dict[str, dict | None]:
    return {area_id: typical_price(rows, property_type) for area_id, rows in type_market(connection, area_ids).items()}


# search_places venues (M11): named places (a pool, a sports centre, a gym) from the place table, by name. Round 2:
# none OSM marks closed (place_poi's raw tags), and a pool's length when OSM gives one.
VENUE_SQL = """-- evidence:venue-search
SELECT a.id, a.name, a.kind, a.sport, ST_Y(a.location) AS latitude, ST_X(a.location) AS longitude,
  t.tags->>'length' AS length
FROM place_amenity a
LEFT JOIN place_poi t ON t.id = a.id
WHERE a.name ILIKE %(pattern)s AND NOT """ + personal_places.closed_sql("t") + """
ORDER BY (lower(a.name) = %(exact)s) DESC, length(a.name), a.name
LIMIT %(limit)s"""
VENUE_QUERY_MAX = 60


def venues(connection: Any, query: str, limit: int = 5, served: Scope | None = None) -> list[dict]:
    """Up to `limit` named places whose name contains the query (exact names first); [] for a short query. Each says
    whether its facilities are known (personal_places.venue_facts): the data never says whether it is open."""
    key = " ".join(query.lower().split())[:VENUE_QUERY_MAX]
    if len(key) < 4:
        return []
    pattern = "%" + key.replace("\\", "").replace("%", "").replace("_", "\\_") + "%"
    scope = served or current_scope()
    rows = connection.execute(VENUE_SQL, {"pattern": pattern, "exact": key, "limit": limit * 3})
    return [{"id": row["id"], "name": row["name"], "kind": row["kind"], "sport": row.get("sport"),
             "latitude": round(float(row["latitude"]), 6), "longitude": round(float(row["longitude"]), 6),
             **personal_places.venue_facts(row.get("length"))}
            for row in rows if scope.contains(float(row["latitude"]), float(row["longitude"]))][:limit]


# find_areas nearestTopSchool: for a shortlisted area, which of its region's top N schools is the nearest.
NEAREST_TOP_SCHOOL_SQL = """-- evidence:nearest-top-school
SELECT DISTINCT ON (g.id) g.id AS geography_id, s.urn, s.name,
  round(ST_Distance(s.location::geography, ST_PointOnSurface(g.geometry)::geography))::integer AS metres
FROM area_geography g JOIN school s ON s.urn = ANY(%(urns)s)
WHERE g.id = ANY(%(ids)s)
ORDER BY g.id, ST_Distance(s.location::geography, ST_PointOnSurface(g.geometry)::geography)"""


def nearest_top_schools(connection: Any, area_ids: list[str], phase: str, top: int, rank_by: str = "results",
                        selective: bool | None = None, gender: str | None = None) -> dict[str, dict]:
    """area id -> {name, urn, rank, metres, selective, gender, faith}: the nearest of its region's top `top` schools of
    the phase (of those the rule's selective and gender keep), described as the map's point does."""
    active = list(connection.execute("SELECT release_id FROM active_product_release"))
    release_id = active[0]["release_id"] if active else ""
    region_map = regions.area_regions_on(connection)
    by_region: dict[str | None, list[str]] = {}
    for area_id in area_ids:
        by_region.setdefault(region_map.get(area_id), []).append(area_id)
    points = {point["urn"]: point for point in personal_places.school_points(connection, release_id)}
    out: dict[str, dict] = {}
    for region, ids in by_region.items():
        urns = [urn for urn, _ in personal_places.top_schools(connection, release_id, phase, rank_by, region, selective,
                                                              gender)[:top]]
        if not urns:
            continue
        rank = {urn: index + 1 for index, urn in enumerate(urns)}
        for row in connection.execute(NEAREST_TOP_SCHOOL_SQL, {"urns": urns, "ids": ids}):
            point = points.get(row["urn"])
            out[row["geography_id"]] = {"name": row["name"], "urn": row["urn"], "rank": rank.get(row["urn"]),
                                        "metres": row["metres"],
                                        "selective": bool(point.get("selective")) if point else None,
                                        "gender": school_filter.point_gender(point) if point else None,
                                        "faith": point.get("faith") if point else None}
    return out


# Rent mode (migration 029): every LSOA reads its borough's average private rent for the bedroom
# cell (ONS PIPR, latest month), carried by the borough the way matching expects. PIPR has no
# studio figure, so a studio search has no rent row and budget fit stays unknown.
RENT_CELLS = {1: "1 bedroom", 2: "2 bedrooms", 3: "3 bedrooms"}

RENT_TABLE_SQL = """-- evidence:rent-table
SELECT to_regclass('borough_rent') IS NOT NULL AS t"""

RENT_SQL = """-- evidence:borough-rent
SELECT lsoa.id AS geography_id, lsoa.name, 'affordability' AS factor_id,
  rent.monthly_rent AS raw_value, NULL::numeric AS utility, 'GBP/month' AS unit, rent.bedrooms,
  msoa.parent_id AS carrier_geography_id, 'fallback' AS quality, rent.source_release_id,
  rent.period, (SELECT release_id FROM active_product_release) AS product_release_id,
  msoa.id AS msoa_id, borough.name AS borough_name
FROM borough_rent rent
JOIN area_geography borough ON borough.id = 'uk:lad:' || rent.area_code
JOIN area_geography msoa ON msoa.parent_id = borough.id AND msoa.kind = 'msoa'
JOIN area_geography lsoa ON lsoa.parent_id = msoa.id AND lsoa.kind = 'lsoa'
WHERE rent.bedrooms = %s AND rent.period = (SELECT max(period) FROM borough_rent)
  AND (%s::text[] IS NULL OR lsoa.id = ANY(%s::text[]) OR msoa.id = ANY(%s::text[]) OR borough.id = ANY(%s::text[]))"""


def rent_cell(bedrooms: int) -> str | None:
    """PIPR's bedroom cell, worded as matching's (`_rent_bedroom_cell`); None for a studio."""
    if bedrooms <= 0:
        return None
    return RENT_CELLS.get(bedrooms, "4 or more bedrooms")


def rent_rows(connection: Any, bedrooms: int, area_ids: list[str] | None = None, served: Scope | None = None) -> list[dict]:
    """Borough rent rows per LSOA (of the scope, when given); `area_ids` may name LSOAs, MSOAs or boroughs.
    Empty for a studio or before migration 029 is loaded."""
    cell = rent_cell(bedrooms)
    if cell is None or not list(connection.execute(RENT_TABLE_SQL))[0]["t"]:
        return []
    return list(connection.execute(served.rows(RENT_SQL) if served else RENT_SQL, (cell, *[area_ids] * 4)))


# Zones expand to LSOA sets. Station walks are pinned to the active release;
# the borough walk is LSOA -> MSOA -> borough through area_geography.parent_id.
ZONE_STATION_SQL = """-- evidence:zone-station
SELECT walk.geography_id
FROM lsoa_station_walk walk
JOIN product_release_member member ON member.source_release_id = walk.source_release_id
WHERE member.release_id = (SELECT release_id FROM active_product_release)
  AND walk.station_id = %s AND walk.median_minutes <= %s"""

ZONE_BOROUGH_SQL = """-- evidence:zone-borough
SELECT lsoa.id AS geography_id
FROM area_geography lsoa
JOIN area_geography msoa ON msoa.id = lsoa.parent_id
WHERE lsoa.kind = 'lsoa' AND msoa.parent_id = %s"""


# find_areas expands borough and MSOA exclusions to their LSOAs (#218), the way Where
# zones resolve; unknown ids fail fast with a typed invalid-query error.
KNOWN_GEOGRAPHIES_SQL = """-- evidence:known-geographies
SELECT id FROM area_geography WHERE id = ANY(%s) AND kind::text IN """ + kinds.SQL_LIST

EXPAND_AREAS_SQL = """-- evidence:expand-area-ids
SELECT lsoa.id AS geography_id
FROM area_geography lsoa
JOIN area_geography msoa ON msoa.id = lsoa.parent_id
JOIN area_geography borough ON borough.id = msoa.parent_id
WHERE lsoa.kind = 'lsoa'
  AND (lsoa.id = ANY(%s) OR msoa.id = ANY(%s) OR borough.id = ANY(%s))"""


def expand_area_ids(connection: Any, area_ids: list[str]) -> tuple[set[str], set[str]]:
    """(LSOA ids, unknown ids) for LSOA, MSOA and borough geography ids."""
    ids = sorted(set(area_ids))
    known = {row["id"] for row in connection.execute(KNOWN_GEOGRAPHIES_SQL, (ids,))}
    unknown = set(ids) - known
    if unknown:
        return set(), unknown
    expanded = {row["geography_id"] for row in connection.execute(EXPAND_AREAS_SQL, (ids, ids, ids))}
    return expanded, set()
# find_areas validates its station and borough ids up front (#217): unknown ids fail
# with a typed invalid-query error instead of silently matching nothing.
KNOWN_STATIONS_SQL = """-- evidence:known-stations
SELECT s.id, s.name
FROM station s
JOIN product_release_member member ON member.source_release_id = s.source_release_id
WHERE member.release_id = (SELECT release_id FROM active_product_release)
  AND s.id = ANY(%s)"""

KNOWN_BOROUGHS_SQL = """-- evidence:known-boroughs
SELECT g.id
FROM area_geography g
WHERE g.kind = 'lad' AND g.id = ANY(%s)"""


def known_zone_references(connection: Any, station_ids: list[str],
                          borough_ids: list[str]) -> tuple[dict[str, str | None], set[str]]:
    """Station ids the active release knows, with their names, and borough ids; anything else is unknown."""
    known_stations = {row["id"]: row.get("name") for row in connection.execute(KNOWN_STATIONS_SQL, (sorted(station_ids),))} \
        if station_ids else {}
    known_boroughs = {row["id"] for row in connection.execute(KNOWN_BOROUGHS_SQL, (sorted(borough_ids),))} \
        if borough_ids else set()
    return known_stations, known_boroughs


# A drawn zone: every LSOA its polygon touches (corners are [latitude, longitude]; ST_MakeValid
# repairs a ring that crosses itself).
ZONE_POLYGON_SQL = """-- evidence:zone-polygon
SELECT g.id AS geography_id
FROM area_geography g
WHERE g.kind = 'lsoa'
  AND ST_Intersects(g.geometry, ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326)))"""


def polygon_geojson(points: Any) -> str:
    """GeoJSON Polygon (lon, lat order, ring closed) for a drawn zone's [latitude, longitude] corners."""
    ring = [[lon, lat] for lat, lon in points]
    return json.dumps({"type": "Polygon", "coordinates": [ring + ring[:1]]})


def zone_lsoas(connection: Any, zones: Any) -> set[str] | None:
    """LSOA ids inside any of the (validated) zones; None when there are no zones."""
    if not zones:
        return None
    found: set[str] = set()
    for zone in zones:
        if zone["kind"] == "station":
            rows = connection.execute(ZONE_STATION_SQL, (zone["stationId"], zone["maxWalkMinutes"]))
        elif zone["kind"] == "borough":
            rows = connection.execute(ZONE_BOROUGH_SQL, (zone["id"],))
        elif zone["kind"] == "polygon":
            rows = connection.execute(ZONE_POLYGON_SQL, (polygon_geojson(zone["points"]),))
        else:
            found.update(zone["ids"])
            continue
        found.update(row["geography_id"] for row in rows)
    return found


# A Where zone's outline on the map. A borough is its own boundary; a station's walk and a list of areas are
# the union of their LSOAs, so the outline is exactly what counts as inside. Simplified (~10 m), 5 decimals.
ZONE_SHAPE_BOROUGH_SQL = """-- evidence:zone-shape-borough
SELECT ST_AsGeoJSON(ST_SimplifyPreserveTopology(g.geometry, 0.0001), 5) AS geometry
FROM area_geography g WHERE g.id = %s AND g.kind = 'lad'"""

ZONE_SHAPE_LSOAS_SQL = """-- evidence:zone-shape-lsoas
SELECT ST_AsGeoJSON(ST_SimplifyPreserveTopology(ST_UnaryUnion(ST_Collect(g.geometry)), 0.0001), 5) AS geometry
FROM area_geography g WHERE g.kind = 'lsoa' AND g.id = ANY(%s)"""


def zone_shapes(connection: Any, zones: Any) -> list[dict | None]:
    """Per (validated) zone, in order, its outline as a GeoJSON geometry; None for a drawn polygon (the
    client has its corners) and for a zone with nothing inside (a station with no area in walking range)."""
    shapes: list[dict | None] = []
    for zone in zones or []:
        rows: Any = []
        if zone["kind"] == "borough":
            rows = connection.execute(ZONE_SHAPE_BOROUGH_SQL, (zone["id"],))
        elif zone["kind"] in ("station", "lsoas"):
            ids = (sorted(row["geography_id"] for row in connection.execute(ZONE_STATION_SQL, (zone["stationId"], zone["maxWalkMinutes"])))
                   if zone["kind"] == "station" else list(zone["ids"]))
            rows = connection.execute(ZONE_SHAPE_LSOAS_SQL, (ids,)) if ids else []
        found = [row["geometry"] for row in rows if row.get("geometry")]
        shapes.append(json.loads(found[0]) if found else None)
    return shapes


def load_zone_lsoas(zones: Any, connect: Callable[[], Any] | None = None) -> set[str] | None:
    if not zones:
        return None
    with (connect or evidence_connection)() as connection:
        return zone_lsoas(connection, zones)


def load_zone_distances(inside: set[str] | None, soft: float,
                        connect: Callable[[], Any] | None = None) -> dict[str, float] | None:
    """Metres from every LSOA to the zones (0 inside; match_model.zone_distances) for the Where criterion.
    None without zones, or when the area points cannot be read: the match then scores inside
    as 1 and outside as beyond the soft edge."""
    if inside is None:
        return None
    from . import match_model
    try:
        with (connect or evidence_connection)() as connection:
            release = list(connection.execute("SELECT release_id FROM active_product_release"))
            areas = personal_places.area_points(connection, release[0]["release_id"] if release else "")
    except Exception:  # noqa: BLE001 - distances refine the Where fit; inside/outside still works without them
        logger.warning("zone distances unavailable", exc_info=True)
        answer_cache.spoil()
        return None
    points = {area["geography_id"]: (area["lat"], area["lon"]) for area in areas
              if area.get("lat") is not None and area.get("lon") is not None}
    return match_model.zone_distances(inside, points, soft) if points else None


def match_zones(profile: Mapping[str, Any], load_lsoas: Callable[[Any], set[str] | None] = load_zone_lsoas,
                load_distances: Callable[[set[str] | None, float], dict | None] | None = None) -> dict:
    """The zone inputs of build_match_pack for a v1 or v2 profile: {"zone_lsoas", "zone_distance"}."""
    from . import match_model

    zones = match_model.profile_zones(profile)
    if not zones:
        return {"zone_lsoas": None, "zone_distance": None}
    inside = load_lsoas(zones)
    distances = (load_distances or load_zone_distances)(inside, match_model.soft_metres(profile))
    return {"zone_lsoas": inside, "zone_distance": distances}


def _store_analytics(connection, event: Mapping[str, Any]) -> None:
    connection.execute(
        """INSERT INTO profile_analytics_event
        (market, budget_band, bedrooms, forecast_horizon, factor_weights,
         destination_count, destination_modes, school_phases)
        VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, %s)""",
        (
            event["market"], event["budgetBand"], event["bedrooms"],
            event["forecastHorizon"], json.dumps(event["factorWeights"]),
            event["destinationCount"], event["destinationModes"], event["schoolPhases"],
        ),
    )


_POOL = None


def _pool():
    """One process-wide pool; a connection per request was the bottleneck for
    tile bursts. Each `connection()` block commits on success, rolls back on
    error, exactly like the `psycopg.connect` context manager it replaces."""
    global _POOL
    if _POOL is None:
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool

        _POOL = ConnectionPool(
            _database_url(),
            min_size=1,
            max_size=int(os.environ.get("CLOSE_KNIT_DB_POOL_SIZE", "10")),
            # A runaway query ends as 503 query-timeout (errors.py) instead of holding a pool slot.
            # force_custom_plan: after five calls a generic plan turned z15+ tiles from ~20 ms into
            # ~1.5 s; jit=off: compiling cost ~300 ms on some sale tiles (measured on prod).
            kwargs={"row_factory": dict_row,
                    "options": f"-c statement_timeout={_statement_timeout_ms()} "
                               "-c plan_cache_mode=force_custom_plan -c jit=off"},
            configure=_read_as_active if _AS_ACTIVE else None,
            open=True,
        )
    return _POOL


_AS_ACTIVE: str | None = None


def read_as_active(release_id: str) -> None:
    """For release_build --release only, before the pool opens: every connection of this process reads
    `release_id` as the active release, so a staged release is built before it goes live. A session's temporary
    view shadows the table (pg_temp comes first in the search path); the real active release is its previous."""
    global _AS_ACTIVE
    if _POOL is not None:
        raise RuntimeError("read_as_active must run before the pool opens")
    _AS_ACTIVE = release_id


AS_ACTIVE_SQL = """-- release-build:as-active
CREATE TEMP VIEW active_product_release AS
SELECT true AS singleton, {release}::text AS release_id, real.release_id AS previous_release_id, now() AS updated_at
FROM public.active_product_release real
RIGHT JOIN (SELECT 1) one ON true"""


def _read_as_active(connection: Any) -> None:
    from psycopg import sql

    connection.execute(sql.SQL(AS_ACTIVE_SQL).format(release=sql.Literal(_AS_ACTIVE)))
    connection.commit()


def close_pool() -> None:
    """For one-shot CLIs: stop the pool's threads so the process exits at once."""
    global _POOL
    if _POOL is not None:
        _POOL.close()
        _POOL = None


def _statement_timeout_ms() -> int:
    return int(os.environ.get("CLOSE_KNIT_DB_STATEMENT_TIMEOUT_MS") or "20000")


@contextlib.contextmanager
def evidence_connection() -> Iterator[Any]:
    with _pool().connection() as connection:
        yield connection


def _database_url() -> str:
    try:
        return os.environ["CLOSE_KNIT_DATABASE_URL"]
    except KeyError as error:
        raise RuntimeError("CLOSE_KNIT_DATABASE_URL is required") from error


READINESS_SQL = """-- health:readiness
SELECT active.release_id, active.previous_release_id,
  release.validation_status, release.assets
FROM active_product_release active
JOIN product_release release ON release.id = active.release_id"""

READINESS_SOURCES_SQL = """-- health:sources
SELECT member.source_release_id AS id, source.retrieved_at
FROM active_product_release active
JOIN product_release_member member ON member.release_id = active.release_id
JOIN source_release source ON source.id = member.source_release_id"""

# The checks deploy/preflight.sh runs too (migration 134): England's typical-price coverage per region, and the
# active release's tier-0/1 artifacts against what its build left.
READINESS_DATA_SQL = """-- health:data
SELECT check_name, ok, detail FROM release_data_health()"""
DATA_CHECK_CODES = {"typical-price-coverage": "price-coverage-low", "release-artifacts": "release-artifacts-missing"}

READY_CODE = "ready"
BLOCKING_CODES = ("refresh-failed", "missing-tile-asset")
SOURCE_FRESHNESS_PATH = __file__.rsplit("/", 1)[0] + "/fixtures/source-freshness.json"
CORRECTION_ROUTES = {"publisher-error": "publisher", "transformation-error": "transformation"}
RUN_SUMMARY_FIELDS = (
    "releaseId", "status", "members", "rejectedRows",
    "quarantinedJoins", "lastPublication", "rollbackRef",
)


class CorrectionError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def assess_readiness(state: Mapping[str, Any]) -> dict:
    active = state.get("activeReleaseId")
    if active is None:
        code = _empty_code(state)
        check = _empty_check(state, code)
        return _report("not-ready", code, None, [check], [check])
    checks = [_refresh_check(state), _assets_check(state),
              _freshness_check(state), _coverage_check(state), *_data_checks(state)]
    return _combine(active, checks)


def _data_checks(state: Mapping[str, Any]) -> list[dict]:
    """release_data_health()'s rows as checks; a failing one degrades the report (not 503: the release serves)."""
    return [{"check": row["check_name"], "ok": bool(row["ok"]),
             "code": READY_CODE if row["ok"] else DATA_CHECK_CODES.get(row["check_name"], "data-check-failed"),
             "detail": row["detail"]}
            for row in state.get("dataChecks") or []]


def load_readiness(
    connect: Any,
    *,
    now: str | None = None,
    required_assets: tuple = ("tiles/",),
    stale_after_days: Mapping[str, int] | None = None,
    rejected_rows: int = 0,
    quarantined_joins: tuple = (),
    last_run: Mapping[str, Any] | None = None,
) -> dict:
    with connect() as connection:
        rows = list(connection.execute(READINESS_SQL))
        sources = list(connection.execute(READINESS_SOURCES_SQL)) if rows else []
        data_checks = list(connection.execute(READINESS_DATA_SQL)) if rows else []
    if not rows:
        return assess_readiness({"activeReleaseId": None, "lastRun": last_run})
    row = rows[0]
    return assess_readiness({
        "activeReleaseId": row["release_id"],
        "previousReleaseId": row["previous_release_id"],
        "validationStatus": row["validation_status"],
        "assets": list(row["assets"] or []),
        "requiredAssets": list(required_assets),
        "sources": [_source_state(source, stale_after_days) for source in sources],
        "now": now or _today(),
        "rejectedRows": rejected_rows,
        "quarantinedJoins": list(quarantined_joins),
        "lastRun": last_run,
        "dataChecks": data_checks,
    })


def health_http_status(report: Mapping[str, Any]) -> int:
    return 503 if report["status"] == "not-ready" else 200


def health_log_line(report: Mapping[str, Any]) -> str:
    return ("data-health status={} code={} release={} reasons={}").format(
        report["status"], report["code"],
        report["productReleaseId"], len(report["unavailableReasons"]))


def log_health_report(report: Mapping[str, Any]) -> Mapping[str, Any]:
    level = logging.INFO
    if report["status"] == "degraded":
        level = logging.WARNING
    if report["status"] == "not-ready":
        level = logging.ERROR
    logger.log(level, health_log_line(report))
    return report


def build_run_summary(summary: Mapping[str, Any]) -> dict:
    missing = sorted(set(RUN_SUMMARY_FIELDS) - set(summary))
    if missing:
        raise ValueError(f"run summary missing: {', '.join(missing)}")
    members = [_checked_member(member) for member in summary["members"]]
    return {
        "releaseId": summary["releaseId"],
        "status": summary["status"],
        "sourceVersions": {m["source"]: m["release"] for m in members},
        "rejectedRows": summary["rejectedRows"],
        "quarantinedJoins": [dict(entry) for entry in summary["quarantinedJoins"]],
        "expectedCadence": {m["source"]: m["cadence"] for m in members},
        "lastPublication": summary["lastPublication"],
        "rollbackRef": summary["rollbackRef"],
    }


CORRECTION_INSERT_SQL = """-- correction:insert
INSERT INTO correction_report (observation_id, product_release_id, source_release_id, kind, description)
VALUES (%s, %s, %s, %s, %s)
RETURNING id"""


def store_correction_report(connect: Callable[[], Any], report: Mapping[str, Any]) -> int:
    """Persist a prepared report; unknown release ids surface as a 400, not a 500."""
    params = (report.get("observationId"), report.get("productReleaseId"),
              report.get("sourceReleaseId"), report["kind"], report.get("description"))
    with connect() as connection:
        try:
            rows = list(connection.execute(CORRECTION_INSERT_SQL, params))
        except Exception as error:
            if _is_foreign_key_violation(error):
                raise CorrectionError("invalid-correction-report",
                                      "correction report names an unknown release") from error
            raise
    return rows[0]["id"]


def _is_foreign_key_violation(error: Exception) -> bool:
    try:
        from psycopg.errors import ForeignKeyViolation
    except ImportError:  # pragma: no cover
        return False
    return isinstance(error, ForeignKeyViolation)


def prepare_correction_report(payload: Mapping[str, Any]) -> dict:
    kind = payload.get("kind")
    if kind not in CORRECTION_ROUTES:
        raise CorrectionError("invalid-correction-report",
                              f"correction kind must be one of {sorted(CORRECTION_ROUTES)}")
    ids = {k: payload[k] for k in
           ("observationId", "productReleaseId", "sourceReleaseId") if payload.get(k)}
    if not ids:
        raise CorrectionError("invalid-correction-report",
                              "correction report needs an observation or release id")
    report = {"status": "received", "kind": kind,
              "route": CORRECTION_ROUTES[kind], **ids}
    description = _clean_description(payload.get("description"))
    if description is not None:
        report["description"] = description
    return report


def _clean_description(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise CorrectionError("invalid-correction-report",
                              "correction description must be text")
    trimmed = value.strip()
    if not trimmed:
        return None
    if len(trimmed) > 2000:
        raise CorrectionError("invalid-correction-report",
                              "correction description must fit in 2000 characters")
    return trimmed


def _checked_member(member: Mapping[str, Any]) -> dict:
    for field in ("source", "release", "cadence"):
        if field not in member:
            raise ValueError(f"run summary member missing: {field}")
    return dict(member)


def _combine(active: str, checks: list) -> dict:
    failing = [check for check in checks if not check["ok"]]
    blocking = [c for c in failing if c["code"] in BLOCKING_CODES]
    if blocking:
        return _report("not-ready", blocking[0]["code"], active, checks, failing)
    if failing:
        return _report("degraded", failing[0]["code"], active, checks, failing)
    return _report("ready", READY_CODE, active, checks, [])


def _report(status: str, code: str, active: Any, checks: list, failing: list) -> dict:
    """unavailableReasons are diagnostics (ids, dates); notice is the first failing check's words for people
    ("Sales data last updated Sep 2026"), null when none has any: the page shows it and keeps the ids behind details."""
    notice = next((check["notice"] for check in failing if check.get("notice")), None)
    return {"status": status, "code": code, "productReleaseId": active,
            "checks": checks, "notice": notice,
            "unavailableReasons": [check["detail"] for check in failing]}


def _empty_code(state: Mapping[str, Any]) -> str:
    last = state.get("lastRun") or {}
    if last.get("status") == "failed":
        return "refresh-failed"
    return "empty-database"


def _empty_check(state: Mapping[str, Any], code: str) -> dict:
    if code == "refresh-failed":
        last = state.get("lastRun") or {}
        detail = (f"refresh {last.get('releaseId')} failed and no usable "
                  "release is loaded; previous publication is retained")
    else:
        detail = "no active product release is loaded"
    return {"check": "active-release", "ok": False, "code": code, "detail": detail}


def _refresh_check(state: Mapping[str, Any]) -> dict:
    if state.get("validationStatus") == "passed":
        return {"check": "publication", "ok": True, "code": READY_CODE,
                "detail": "active release validation passed"}
    return {"check": "publication", "ok": False, "code": "refresh-failed",
            "detail": (f"release {state.get('activeReleaseId')} validation is "
                       f"{state.get('validationStatus')}; last usable release is retained")}


def _assets_check(state: Mapping[str, Any]) -> dict:
    assets = state.get("assets") or []
    missing = [r for r in state.get("requiredAssets") or []
               if not any(a.startswith(r) for a in assets)]
    if not missing:
        return {"check": "tile-assets", "ok": True, "code": READY_CODE,
                "detail": "required tile assets are present"}
    return {"check": "tile-assets", "ok": False, "code": "missing-tile-asset",
            "detail": (f"release {state.get('activeReleaseId')} is missing "
                       f"required tile assets: {', '.join(missing)}")}


def _freshness_check(state: Mapping[str, Any]) -> dict:
    today = _as_date(state.get("now")) or _as_date(_today())
    stale = [s for s in state.get("sources") or [] if _is_stale(s, today)]
    if not stale:
        return {"check": "source-freshness", "ok": True, "code": READY_CODE,
                "detail": "all sources are within expected cadence"}
    return {"check": "source-freshness", "ok": False, "code": "stale-source",
            "detail": _stale_detail(stale[0]), "notice": _stale_notice(stale[0])}


def _coverage_check(state: Mapping[str, Any]) -> dict:
    rejected = state.get("rejectedRows") or 0
    quarantined = state.get("quarantinedJoins") or []
    if not quarantined and rejected <= 0:
        return {"check": "join-coverage", "ok": True, "code": READY_CODE,
                "detail": "join coverage is complete"}
    joins = sorted({entry.get("join", "unknown") for entry in quarantined})
    where = ", ".join(joins) if joins else "unmatched rows"
    return {"check": "join-coverage", "ok": False, "code": "quarantined-join",
            "detail": (f"{rejected} rejected rows quarantined at {where}; "
                       "affected values are unavailable, never zero")}


def _is_stale(source: Mapping[str, Any], today: Any) -> bool:
    retrieved = _as_date(source.get("retrievedAt"))
    if retrieved is None or today is None:
        return True
    days = source.get("staleAfterDays") or stale_after_days_for(source.get("release") or "")
    return (today - retrieved).days > int(days)


def _stale_detail(source: Mapping[str, Any]) -> str:
    return (f"source {source.get('sourceId')} release {source.get('release')} "
            f"retrieved {source.get('retrievedAt')} exceeds the "
            f"{source.get('staleAfterDays')}-day expected cadence")


def _stale_notice(source: Mapping[str, Any]) -> str:
    """'Sales data last updated Sep 2026': the source's topic (source-freshness.json) and the month it was retrieved."""
    topic = _window_for(source.get("release") or source.get("sourceId") or "").get("topic") or "Some data"
    retrieved = _as_date(source.get("retrievedAt"))
    return f"{topic} last updated {retrieved:%b %Y}" if retrieved else f"{topic} may be out of date"


_source_windows: dict | None = None


def _freshness_windows() -> dict:
    global _source_windows
    if _source_windows is None:
        with open(SOURCE_FRESHNESS_PATH, encoding="utf-8") as handle:
            _source_windows = json.load(handle)
    return _source_windows


def stale_after_days_for(release_id: str) -> int:
    """The freshness window of a source release: the longest matching prefix in source-freshness.json."""
    window = _window_for(release_id)
    return int(window.get("staleAfterDays") or _freshness_windows()["defaultStaleAfterDays"])


def _window_for(release_id: str) -> Mapping[str, Any]:
    """The longest source-freshness.json window whose prefix the release id starts with; {} for none."""
    matches = [w for w in _freshness_windows()["windows"] if release_id.startswith(w["prefix"])]
    return max(matches, key=lambda w: len(w["prefix"])) if matches else {}


def _source_state(source: Mapping[str, Any], stale_after_days: Any) -> dict:
    release_id = source["id"]
    days = (stale_after_days or {}).get(release_id) or stale_after_days_for(release_id)
    return {"sourceId": release_id, "release": release_id,
            "retrievedAt": _as_text(source.get("retrieved_at")),
            "staleAfterDays": days}


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _as_date(value: Any) -> Any:
    try:
        return datetime.date.fromisoformat(str(value)[:10])
    except (ValueError, TypeError):
        return None


def _today() -> str:
    return datetime.date.today().isoformat()
