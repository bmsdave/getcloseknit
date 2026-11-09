"""Green share and rural-urban class of every English area, as map layers (metric_definition + metric_value).

  green-share      % of the area's land that is public greenspace, woodland or open natural land on OpenStreetMap
  woodland-share   % of the area's land that is woodland on OpenStreetMap
  rural-share      % of the area's output areas ONS classes as rural (Rural Urban Classification 2021)
  rural-urban      the LSOA's class, 1-6 from "Urban: nearer to a major town or city" to "Smaller rural: further
                   from a major town or city" (the class most of its output areas have)

Every level holds its own rows (storedLevels): LSOAs, then MSOAs, LADs, regions and England summed from their
LSOAs' land (green) or output areas (rural), never a median of LSOAs.

  # 1. OSM polygons (the England extract) -> $AE_WORK/green.geojsonseq, with osmium:
  osmium tags-filter -o green.osm.pbf england.osm.pbf a/leisure=park,nature_reserve,common,recreation_ground,\
      garden,village_green a/landuse=forest,village_green,recreation_ground a/natural=wood,heath,scrub,grassland,\
      moor,fell,wetland
  osmium export -f geojsonseq --geometry-types=polygon -o green.geojsonseq green.osm.pbf
  # 2. per-LSOA areas, intersected in PostGIS (temporary tables; a local database with the England geography):
  AE_WORK=~/data/aework/green python3 etl_green_rural.py green <database-url>      -> green-lsoa.tsv
  # 3. ONSPD's output-area classes (ruc21ind) per LSOA:
  AE_WORK=~/data/aework/green python3 etl_green_rural.py rural <ONSPD zip>          -> rural-lsoa.tsv
  # 4. the production bundle (reads the hierarchy from the database, writes nothing there):
  AE_WORK=~/data/aework/green python3 etl_green_rural.py bundle <database-url> out.sql.gz

Production applies the bundle in one transaction (release_bundle.py): it inserts both source releases, replaces
the four metrics and stages + activates a release with them.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sys
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator

import release_bundle as rb

WORK = os.environ.get("AE_WORK", os.path.expanduser("~/data/aework/green"))
ETL_VERSION = "close-knit-green-rural-1"
OSM_SOURCE = "src-osm-green-share-england-2026-10"
RUC_SOURCE = "src-ons-ruc21-onspd-2026-08"
OSM_DATE, RUC_DATE = "2026-10-28", "2026-08-01"
GREEN_TSV, RURAL_TSV = "green-lsoa.tsv", "rural-lsoa.tsv"
NATION = "uk:nation:E92000001"
LEVELS = ["lsoa", "msoa", "lad", "region", "nation"]

WOOD, NATURAL, PUBLIC = 1, 2, 3
PUBLIC_LEISURE = {"park", "nature_reserve", "common", "recreation_ground", "village_green"}
PUBLIC_LANDUSE = {"village_green", "recreation_ground"}
NATURAL_LAND = {"heath", "scrub", "grassland", "moor", "fell", "wetland"}
CLOSED = {"private", "no"}

# RUC21 (ONS, at output area): urban to rural, nearer before further, as ONS lists them.
RUC_CLASSES = {"UN1": 1, "UF1": 2, "RLN1": 3, "RLF1": 4, "RSN1": 5, "RSF1": 6}
RUC_NAMES = {1: "Urban: nearer to a major town or city", 2: "Urban: further from a major town or city",
             3: "Larger rural: nearer to a major town or city", 4: "Larger rural: further from a major town or city",
             5: "Smaller rural: nearer to a major town or city", 6: "Smaller rural: further from a major town or city"}
RURAL = {3, 4, 5, 6}


def classify(tags: dict) -> int | None:
    """WOOD, NATURAL, PUBLIC or None (left out) for one OSM polygon's tags."""
    if tags.get("access") in CLOSED:
        return None
    if tags.get("landuse") == "forest" or tags.get("natural") == "wood":
        return WOOD
    if tags.get("natural") in NATURAL_LAND:
        return NATURAL
    if tags.get("leisure") in PUBLIC_LEISURE or tags.get("landuse") in PUBLIC_LANDUSE:
        return PUBLIC
    # Most leisure=garden polygons are private gardens; a named one with no closed access is a public garden.
    if tags.get("leisure") == "garden" and tags.get("name") and tags.get("garden:type") not in ("residential", "private"):
        return PUBLIC
    return None


def features(lines: Iterable[str]) -> Iterator[tuple[int, str]]:
    """(class, GeoJSON geometry text) for each kept polygon of an osmium geojsonseq export."""
    for line in lines:
        line = line.strip().lstrip("\x1e")
        if not line:
            continue
        feature = json.loads(line)
        cls = classify(feature.get("properties") or {})
        if cls is not None and feature.get("geometry"):
            yield cls, json.dumps(feature["geometry"], separators=(",", ":"))


# Per-LSOA land, green and woodland m² (British National Grid). Polygons are cut into small pieces first, so
# each LSOA unions only the pieces it touches.
GREEN_SQL = [
    "CREATE TEMP TABLE green_raw (cls smallint, geojson text)",
    "COPY green_raw (cls, geojson) FROM STDIN",
    """CREATE TEMP TABLE green_piece AS
       SELECT cls, ST_Subdivide(ST_MakeValid(ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(geojson), 4326), 27700)),
                                128) AS geom
       FROM green_raw""",
    "CREATE INDEX ON green_piece USING gist (geom)",
    "ANALYZE green_piece",
    """CREATE TEMP TABLE green_lsoa AS
       SELECT id, ST_Transform(geometry, 27700) AS geom FROM area_geography WHERE kind = 'lsoa'""",
]
AREAS_SQL = """SELECT l.id, ST_Area(l.geom) AS land,
  coalesce((SELECT ST_Area(ST_UnaryUnion(ST_Collect(ST_Intersection(l.geom, p.geom))))
            FROM green_piece p WHERE p.geom && l.geom AND ST_Intersects(p.geom, l.geom)), 0) AS green,
  coalesce((SELECT ST_Area(ST_UnaryUnion(ST_Collect(ST_Intersection(l.geom, p.geom))))
            FROM green_piece p WHERE p.cls = 1 AND p.geom && l.geom AND ST_Intersects(p.geom, l.geom)), 0) AS wood
FROM green_lsoa l ORDER BY l.id"""


def green(url: str) -> None:
    import psycopg

    path = os.path.join(WORK, "green.geojsonseq")
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        cur.execute(GREEN_SQL[0])
        kept = Counter()
        with open(path, encoding="utf-8") as handle, cur.copy(GREEN_SQL[1]) as copy:
            for cls, geometry in features(handle):
                kept[cls] += 1
                copy.write_row((cls, geometry))
        print(f"green: kept {dict(kept)} polygons", flush=True)
        for statement in GREEN_SQL[2:]:
            cur.execute(statement)
        rows = cur.execute(AREAS_SQL).fetchall()
    with open(os.path.join(WORK, GREEN_TSV), "w", encoding="utf-8") as out:
        for area_id, land, green_m2, wood_m2 in rows:
            out.write(f"{area_id}\t{land:.0f}\t{min(green_m2, land):.0f}\t{min(wood_m2, land):.0f}\n")
    print(f"green: {len(rows)} LSOAs -> {GREEN_TSV}", flush=True)


def onspd_classes(rows: Iterable[dict]) -> dict[str, Counter]:
    """{LSOA 2021 code: Counter of its output areas' RUC21 classes} for English output areas (each OA once)."""
    seen: dict[str, tuple[str, int]] = {}
    for row in rows:
        oa, lsoa, code = row.get("oa21cd") or "", row.get("lsoa21cd") or "", row.get("ruc21ind") or ""
        if oa.startswith("E00") and lsoa.startswith("E01") and code in RUC_CLASSES and oa not in seen:
            seen[oa] = (lsoa, RUC_CLASSES[code])
    out: dict[str, Counter] = defaultdict(Counter)
    for lsoa, cls in seen.values():
        out[lsoa][cls] += 1
    return out


def lsoa_class(counts: Counter) -> int:
    """The class most of the LSOA's output areas have; a tie goes to the more urban class."""
    return min(counts, key=lambda cls: (-counts[cls], cls))


def rural(zip_path: str) -> None:
    def rows() -> Iterator[dict]:
        with zipfile.ZipFile(zip_path) as archive:
            for name in sorted(archive.namelist()):
                if name.startswith("Data/multi_csv/") and name.endswith(".csv"):
                    with archive.open(name) as handle:
                        yield from csv.DictReader(io.TextIOWrapper(handle, encoding="utf-8-sig"))

    classes = onspd_classes(rows())
    with open(os.path.join(WORK, RURAL_TSV), "w", encoding="utf-8") as out:
        for lsoa in sorted(classes):
            counts = classes[lsoa]
            out.write(f"uk:lsoa:{lsoa}\t{sum(counts.values())}\t{sum(counts[c] for c in RURAL)}\t{lsoa_class(counts)}\n")
    print(f"rural: {len(classes)} LSOAs -> {RURAL_TSV}", flush=True)


def read_tsv(name: str) -> list[list[str]]:
    with open(os.path.join(WORK, name), encoding="utf-8") as handle:
        return [line.rstrip("\n").split("\t") for line in handle if line.strip()]


def roll_up(lsoa: dict[str, tuple[float, ...]], parents: dict[str, str | None], regions: dict[str, str | None]) -> dict:
    """{area id: summed tuple} for every LSOA, its MSOA and LAD, its region and England."""
    out: dict[str, list[float]] = {}

    def add(area_id: str | None, values: tuple[float, ...]) -> None:
        if area_id:
            total = out.setdefault(area_id, [0.0] * len(values))
            for i, value in enumerate(values):
                total[i] += value

    for area_id, values in lsoa.items():
        msoa = parents.get(area_id)
        lad = parents.get(msoa) if msoa else None
        for target in (area_id, msoa, lad, regions.get(area_id), NATION):
            add(target, values)
    return {area_id: tuple(values) for area_id, values in out.items()}


def percentiles(values: dict[str, float | None], kind_of: dict[str, str], regions: dict[str, str | None],
                within_region: bool) -> dict[str, int]:
    """Competition-ranked percentiles (percent_rank x 100) among areas of one kind, in their region or England."""
    groups: dict[tuple, list[tuple[float, str]]] = defaultdict(list)
    for area_id, value in values.items():
        kind = kind_of.get(area_id)
        if value is None or kind not in ("lsoa", "msoa", "lad"):
            continue
        groups[(kind, regions.get(area_id) if within_region else None)].append((value, area_id))
    out = {}
    for rows in groups.values():
        rows.sort()
        n = len(rows)
        first: dict[float, int] = {}
        for index, (value, _) in enumerate(rows):
            first.setdefault(value, index)
        for value, area_id in rows:
            out[area_id] = round(100 * first[value] / (n - 1)) if n > 1 else 0
    return out


def legend(values: Iterable[float], colours: tuple[str, ...]) -> list[dict]:
    """Five strictly ascending quintile stops (as migration 148's metric_quintile_legend)."""
    ordered = sorted(values)
    cuts = [ordered[int(len(ordered) * q)] for q in (0.2, 0.4, 0.6, 0.8)] + [ordered[-1]]
    stops, previous = [], None
    for i, cut in enumerate(cuts):
        value = round(cut, 1)
        if previous is not None and value <= previous:
            value = round(previous + 0.1, 1)
        stops.append({"value": value, "colour": colours[i], "label": f"{value:g}%" + ("+" if i == 4 else "")})
        previous = value
    return stops


GREEN_COLOURS = ("#edf8e9", "#bae4b3", "#74c476", "#31a354", "#006d2c")
RURAL_LEGEND = [{"value": cls, "colour": colour, "label": RUC_NAMES[cls]} for cls, colour in
                zip(range(1, 7), ("#6b6b6b", "#9e9e9e", "#c7e9c0", "#a1d99b", "#74c476", "#31a354"))]
ATTRIBUTION_OSM = "© OpenStreetMap contributors, ODbL 1.0."
ATTRIBUTION_RUC = ("Office for National Statistics, Rural Urban Classification 2021, via the ONS Postcode Directory "
                   "(August 2026). Contains public sector information licensed under the Open Government Licence v3.0.")


def definitions(references: dict[str, dict]) -> dict[str, tuple[str, dict]]:
    """{metric id: (source release id, definition)}; references from the rolled-up values."""
    green_caveats = [
        "OpenStreetMap polygons as mapped: parks, commons, recreation grounds, village greens, nature reserves, named "
        "public gardens, woodland, heath, moor, scrub, grassland and wetland. Farmland, private gardens and road "
        "verges are not counted.",
        "Mapping completeness varies: an unmapped wood or park counts as not green.",
        "Overlapping polygons count once. MSOA, LAD, region and England shares sum their LSOAs' land.",
        "Land is the LSOA's boundary area (ONS 2021 boundaries); tidal water inside a boundary counts as land.",
        ATTRIBUTION_OSM]
    base = {"sourceId": "osm", "sourceName": "OpenStreetMap", "methodologyPath": "/guide/nature",
            "freshness": OSM_DATE[:7], "storedLevels": LEVELS}
    ruc = {"sourceId": "ons-ruc21", "sourceName": "ONS Rural Urban Classification 2021",
           "methodologyPath": "/guide/nature", "freshness": "2021", "storedLevels": LEVELS}
    return {
        "green-share": (OSM_SOURCE, {**base, "label": "Green and natural land", "shortLabel": "Green land",
            "description": "Share of the area's land that is public greenspace, woodland or open natural land "
                           "(heath, moor, grassland, wetland) on OpenStreetMap (October 2026).",
            "caveats": green_caveats, "references": references["green-share"]}),
        "woodland-share": (OSM_SOURCE, {**base, "label": "Woodland", "shortLabel": "Woodland",
            "description": "Share of the area's land that is woodland or forest on OpenStreetMap (October 2026).",
            "caveats": green_caveats, "references": references["woodland-share"]}),
        "rural-share": (RUC_SOURCE, {**ruc, "label": "Rural output areas", "shortLabel": "Rural",
            "description": "Share of the area's output areas (about 125 homes each) that ONS's 2021 Rural Urban "
                           "Classification puts in a rural class (larger or smaller rural).",
            "caveats": ["A settlement classification from the 2021 Census: where homes are, not who lives there.",
                        "Output areas are counted equally. Regions and England sum their output areas.",
                        ATTRIBUTION_RUC], "references": references["rural-share"]}),
        "rural-urban": (RUC_SOURCE, {**ruc, "label": "Rural-urban class", "shortLabel": "Rural-urban",
            "description": "The LSOA's 2021 Rural Urban Classification, 1 to 6: " + "; ".join(
                f"{cls} {name}" for cls, name in RUC_NAMES.items()) + ". The class most of its output areas have.",
            "legend": RURAL_LEGEND, "storedLevels": ["lsoa"], "categories": {str(k): v for k, v in RUC_NAMES.items()},
            "caveats": ["ONS classifies output areas; an LSOA takes the class most of them have (a tie goes to the "
                        "more urban class), so a mixed LSOA can hide a village edge.",
                        "For a wider area read rural-share instead: a class is not averaged.", ATTRIBUTION_RUC]}),
    }


def source_rows() -> list[dict]:
    green_sha = hashlib.sha256(open(os.path.join(WORK, GREEN_TSV), "rb").read()).hexdigest()
    rural_sha = hashlib.sha256(open(os.path.join(WORK, RURAL_TSV), "rb").read()).hexdigest()
    return [
        {"id": OSM_SOURCE, "source_url": "https://download.geofabrik.de/europe/united-kingdom/england.html",
         "release_date": OSM_DATE, "sha256": green_sha, "licence": "ODbL-1.0", "attribution": ATTRIBUTION_OSM,
         "transformation_version": ETL_VERSION, "caveats": ["osm-mapping-completeness", "public-green-woodland-natural"]},
        {"id": RUC_SOURCE, "source_url": "https://geoportal.statistics.gov.uk/search?q=ONSPD",
         "release_date": RUC_DATE, "sha256": rural_sha, "licence": "OGL-3.0", "attribution": ATTRIBUTION_RUC,
         "transformation_version": ETL_VERSION, "caveats": ["lsoa-class-majority-of-output-areas"]},
    ]


HIERARCHY_SQL = "SELECT id, kind::text AS kind, parent_id, region_id, official_code FROM area_geography"


def values_rows(values: dict[str, float | None], kind_of, regions, period: str, counts: dict[str, int]) -> list[list]:
    rp = percentiles(values, kind_of, regions, True)
    cp = percentiles(values, kind_of, regions, False)
    return [[area_id, period, value, rp.get(area_id), cp.get(area_id), counts.get(area_id),
             "observed" if value is not None else "suppressed"] for area_id, value in sorted(values.items())]


def bundle(url: str, out: str) -> None:
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(url, row_factory=dict_row) as conn:
        geo = list(conn.execute(HIERARCHY_SQL))
    kind_of = {row["id"]: row["kind"] for row in geo}
    parents = {row["id"]: row["parent_id"] for row in geo}
    regions = {row["id"]: row["region_id"] for row in geo}
    code_of = {row["id"]: row["official_code"] for row in geo}

    green_rows = {r[0]: (float(r[1]), float(r[2]), float(r[3])) for r in read_tsv(GREEN_TSV) if r[0] in kind_of}
    rural_rows = {r[0]: (float(r[1]), float(r[2])) for r in read_tsv(RURAL_TSV) if r[0] in kind_of}
    classes = {r[0]: int(r[3]) for r in read_tsv(RURAL_TSV) if r[0] in kind_of}
    green_all = roll_up(green_rows, parents, regions)
    rural_all = roll_up(rural_rows, parents, regions)
    share = lambda part, whole: round(100 * part / whole, 1) if whole > 0 else None  # noqa: E731
    metric_values = {
        "green-share": {a: share(v[1], v[0]) for a, v in green_all.items()},
        "woodland-share": {a: share(v[2], v[0]) for a, v in green_all.items()},
        "rural-share": {a: share(v[1], v[0]) for a, v in rural_all.items()},
        "rural-urban": {a: float(c) for a, c in classes.items()},
    }
    counts = {"rural-share": {a: int(v[0]) for a, v in rural_all.items()}}

    def refs(metric: str, period: str) -> dict:
        vals = metric_values[metric]
        return {"period": period, "basis": "summed from LSOAs", "England": vals.get(NATION),
                "regions": {code_of[a]: v for a, v in sorted(vals.items()) if kind_of.get(a) == "region"}}

    defs = definitions({"green-share": refs("green-share", OSM_DATE[:7]),
                        "woodland-share": refs("woodland-share", OSM_DATE[:7]),
                        "rural-share": refs("rural-share", "2021-03")})
    lsoa_only = lambda m: [v for a, v in metric_values[m].items() if kind_of.get(a) == "lsoa" and v is not None]  # noqa: E731
    defs["green-share"][1]["legend"] = legend(lsoa_only("green-share"), GREEN_COLOURS)
    defs["woodland-share"][1]["legend"] = legend(lsoa_only("woodland-share"), GREEN_COLOURS)
    defs["rural-share"][1]["legend"] = [{"value": v, "colour": c, "label": f"{v}%" + ("+" if v == 100 else "")}
                                        for v, c in zip((0, 25, 50, 75, 100), GREEN_COLOURS)]
    periods = {"green-share": f"{OSM_DATE[:7]}-01", "woodland-share": f"{OSM_DATE[:7]}-01",
               "rural-share": "2021-03-01", "rural-urban": "2021-03-01"}
    parts = ["BEGIN;", *(rb.source_release_sql(row) for row in source_rows())]
    columns = ("geography_id", "metric_id", "period", "value", "region_percentile", "country_percentile",
               "sample_count", "quality", "source_release_id")
    for metric, (source, definition) in defs.items():
        unit = "class" if metric == "rural-urban" else "%"
        direction = "neutral" if metric.startswith("rural") else "higher-is-better"
        rows = values_rows(metric_values[metric], kind_of, regions, periods[metric], counts.get(metric, {}))
        parts.append(
            "INSERT INTO metric_definition (id, carrier, unit, direction, definition, source_release_id)\n"
            f"VALUES ({rb.literal(metric)}, 'lsoa', {rb.literal(unit)}, {rb.literal(direction)}, "
            f"{rb.literal(json.dumps(definition))}::jsonb, {rb.literal(source)})\n"
            "ON CONFLICT (id) DO UPDATE SET carrier = EXCLUDED.carrier, unit = EXCLUDED.unit, "
            "direction = EXCLUDED.direction, definition = EXCLUDED.definition, "
            "source_release_id = EXCLUDED.source_release_id;\n"
            f"DELETE FROM metric_value WHERE metric_id = {rb.literal(metric)};")
        parts.append(rb.copy_sql("metric_value", columns,
                                 ([gid, metric, period, value, r, c, n, q, source]
                                  for gid, period, value, r, c, n, q in rows)))
    parts += [rb.stage_sql("green-rural", [OSM_SOURCE, RUC_SOURCE], ["src-osm-green-share-", "src-ons-ruc21-"]),
              "COMMIT;"]
    rb.write(out, parts)
    print(f"bundle: {out}: " + ", ".join(f"{m} {sum(v is not None for v in vals.values())}"
                                          for m, vals in metric_values.items()), flush=True)


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "green" and len(sys.argv) == 3:
        green(sys.argv[2])
    elif command == "rural" and len(sys.argv) == 3:
        rural(sys.argv[2])
    elif command == "bundle" and len(sys.argv) == 4:
        bundle(sys.argv[2], sys.argv[3])
    else:
        sys.exit(__doc__)
