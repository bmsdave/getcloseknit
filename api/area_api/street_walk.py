"""Walking metres along streets for get_places: OS Open Roads centre lines (`road_link`, migration 066) as a graph,
shortest paths from the origin (Dijkstra). The table holds Greater London only, without motorways, slip roads, tunnels
or service lanes; footpaths and cut-throughs across parks are not in it, so a walk can read a little long, never
shorter than the straight line. A point more than SNAP_M from a road (outside London, or no road graph loaded) gets
no route: the caller labels its straight line instead.
"""
from __future__ import annotations

import heapq
from collections.abc import Iterable, Mapping
from typing import Any

SNAP_M = 150
# A route longer than this many straight lines (plus both snaps) is a gap in the graph (a river, a railway the
# links do not bridge), not a walk: no route.
MAX_ROUTE_FACTOR = 3.0
# Places farther than this in a straight line (a walk of 25 minutes or more) keep the straight-line estimate, so a
# 3 km radius never reads every link of a 10 km box (EXPLAIN at Euston: 11,700 links within 3.5 km, 0.24 s).
MAX_LINE_M = 2000
# The links read: a box around the origin this many times the farthest place's straight line, plus a margin.
BOX_FACTOR, BOX_PAD_M = 1.6, 300

LINKS_SQL = """-- street-walk:links
WITH o AS (SELECT ST_Transform(ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326), 27700) AS pt)
SELECT r.id, r.length_m,
  round(ST_X(ST_StartPoint(r.geometry))) AS ax, round(ST_Y(ST_StartPoint(r.geometry))) AS ay,
  round(ST_X(ST_EndPoint(r.geometry))) AS ex, round(ST_Y(ST_EndPoint(r.geometry))) AS ey
FROM road_link r, o WHERE r.geometry && ST_Expand(o.pt, %(half)s)"""

# Each point's nearest link by the gist index, where along it (0-1) and how far off it.
SNAP_SQL = """-- street-walk:snap
WITH pt AS (SELECT t.key, ST_Transform(ST_SetSRID(ST_MakePoint(t.lon, t.lat), 4326), 27700) AS g
            FROM unnest(%(keys)s::text[], %(lons)s::float8[], %(lats)s::float8[]) AS t(key, lon, lat))
SELECT pt.key, s.id, s.f, s.d FROM pt CROSS JOIN LATERAL (
  SELECT r.id, ST_LineLocatePoint(r.geometry, pt.g) AS f, ST_Distance(r.geometry, pt.g) AS d
  FROM road_link r ORDER BY r.geometry <-> pt.g LIMIT 1) s
WHERE s.d <= %(snap)s"""

Node = tuple[float, float]
Snap = tuple[str, float, float]  # link id, fraction along it, metres off it


def shortest(links: Iterable[Mapping[str, Any]], origin: Snap, targets: Mapping[str, Snap],
             limit_m: float) -> dict[str, float]:
    """Metres along the links from the origin's snap to each target's snap (each snap's own metres off the road
    included), for the targets reached within limit_m; a target on a link not read is left out."""
    ends: dict[str, tuple[Node, Node, float]] = {}
    graph: dict[Node, list[tuple[Node, float]]] = {}
    for link in links:
        a, b, length = (link["ax"], link["ay"]), (link["ex"], link["ey"]), float(link["length_m"])
        ends[link["id"]] = (a, b, length)
        graph.setdefault(a, []).append((b, length))
        graph.setdefault(b, []).append((a, length))
    if origin[0] not in ends:
        return {}
    a, b, length = ends[origin[0]]
    heap = [(origin[2] + origin[1] * length, a), (origin[2] + (1 - origin[1]) * length, b)]
    heapq.heapify(heap)
    dist: dict[Node, float] = {}
    while heap:
        metres, node = heapq.heappop(heap)
        if node in dist or metres > limit_m:
            continue
        dist[node] = metres
        for neighbour, step in graph.get(node, ()):
            if neighbour not in dist:
                heapq.heappush(heap, (metres + step, neighbour))
    found: dict[str, float] = {}
    for key, (link_id, fraction, off) in targets.items():
        if link_id not in ends:
            continue
        a, b, length = ends[link_id]
        options = [dist[a] + fraction * length if a in dist else None,
                   dist[b] + (1 - fraction) * length if b in dist else None]
        if link_id == origin[0]:  # the same street: along it, no junction
            options.append(origin[2] + abs(fraction - origin[1]) * length)
        reached = [metres + off for metres in options if metres is not None]
        if reached and min(reached) <= limit_m:
            found[key] = min(reached)
    return found


def walk_metres(connection: Any, origin: tuple[float, float],
                targets: Mapping[str, tuple[float, float, float]]) -> dict[str, float]:
    """{key: metres along streets} from origin (lat, lon) to each target (lat, lon, straight-line metres) the road
    graph reaches, never below the straight line. Keys the graph cannot reach are left out."""
    targets = {key: target for key, target in targets.items() if target[2] <= MAX_LINE_M}
    if not targets:
        return {}
    keys = ["", *targets]
    points = [origin, *((lat, lon) for lat, lon, _ in targets.values())]
    snaps = {row["key"]: (row["id"], float(row["f"]), float(row["d"])) for row in connection.execute(SNAP_SQL, {
        "keys": keys, "lats": [lat for lat, _ in points], "lons": [lon for _, lon in points], "snap": SNAP_M})}
    if "" not in snaps:
        return {}
    farthest = max(line for _, _, line in targets.values())
    links = [dict(row) for row in connection.execute(LINKS_SQL, {
        "lat": origin[0], "lon": origin[1], "half": farthest * BOX_FACTOR + BOX_PAD_M})]
    routes = shortest(links, snaps[""], {key: snap for key, snap in snaps.items() if key},
                      farthest * MAX_ROUTE_FACTOR + 2 * SNAP_M)
    return {key: max(metres, targets[key][2]) for key, metres in routes.items()
            if metres <= targets[key][2] * MAX_ROUTE_FACTOR + 2 * SNAP_M}
