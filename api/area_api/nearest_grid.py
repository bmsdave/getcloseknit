"""Nearest point by a grid in Python: places bucketed into square cells, searched ring by ring outwards.

A nearest-place lookup per LSOA (34,000 across England) used to be one KNN subquery per area in SQL; with a brand or
sport filter the planner walked the whole index per area and ran past the statement timeout. Selecting the matching
points once (a btree on kind and brand) and measuring here takes about a second. Distances are planar metres at the query's latitude (WGS84 lengths of a degree, as PostGIS's geography
distance measures on the spheroid): within 0.1% of the geodesic over the tens of km a nearest place is looked for.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, Iterable, Mapping

MAX_METRES = 15_000.0
MIN_CELL = 250.0  # a dense set (every café in England) still gets cells of a few hundred metres


def metres_per_degree(lat: float) -> tuple[float, float]:
    """WGS84 lengths of a degree of latitude and longitude at a latitude."""
    phi = math.radians(lat)
    return (111132.954 - 559.822 * math.cos(2 * phi) + 1.175 * math.cos(4 * phi),
            111412.84 * math.cos(phi) - 93.5 * math.cos(3 * phi))


_GRID_LAT, _GRID_LON = metres_per_degree(51.5)


def adaptive_cell(points: list[Mapping[str, Any]]) -> float:
    """About one point per cell: sqrt(bounding box / n) metres, at least MIN_CELL."""
    if len(points) < 2:
        return MAX_METRES
    lons = [point["lon"] for point in points]
    lats = [point["lat"] for point in points]
    width = (max(lons) - min(lons)) * _GRID_LON
    height = (max(lats) - min(lats)) * _GRID_LAT
    return max(MIN_CELL, math.sqrt(max(width * height, 1.0) / len(points)))


class Grid:
    """Points ({lon, lat, ...}) bucketed into square cells of ``cell`` metres (a fixed London projection)."""

    def __init__(self, points: Iterable[Mapping[str, Any]], cell: float | None = None) -> None:
        points = list(points)
        self.cell = cell if cell is not None else adaptive_cell(points)
        self.size = len(points)
        self.cells: dict[tuple[int, int], list[Mapping[str, Any]]] = defaultdict(list)
        for point in points:
            self.cells[self._key(point["lon"], point["lat"])].append(point)

    def _key(self, lon: float, lat: float) -> tuple[int, int]:
        return int(math.floor(lon * _GRID_LON / self.cell)), int(math.floor(lat * _GRID_LAT / self.cell))

    def ring(self, lon: float, lat: float, step: int):
        """The points in the cells exactly `step` cells from the point's cell (the square's border only:
        England has ~34,000 areas, so walking every cell of the square cost seconds)."""
        cx, cy = self._key(lon, lat)
        if step == 0:
            yield from self.cells.get((cx, cy), ())
            return
        cells = self.cells
        for x in range(cx - step, cx + step + 1):
            yield from cells.get((x, cy - step), ())
            yield from cells.get((x, cy + step), ())
        for y in range(cy - step + 1, cy + step):
            yield from cells.get((cx - step, y), ())
            yield from cells.get((cx + step, y), ())

    def nearest(self, lon: float, lat: float, max_metres: float = MAX_METRES) -> tuple[Mapping[str, Any], float] | None:
        """(point, metres) of the nearest point within `max_metres`, or None."""
        if not self.size:
            return None
        m_lat, m_lon = metres_per_degree(lat)
        # Cells are `cell` metres wide at London's latitude and narrower further north (England reaches 55.8°N), so
        # the search reaches as far and stops as late as the narrowest cell here needs.
        width = self.cell * min(1.0, m_lon / _GRID_LON)
        best: tuple[Mapping[str, Any], float] | None = None
        for step in range(0, int(max_metres / width) + 2):
            if best is not None and (step - 1) * width * 0.99 > best[1]:
                break
            for point in self.ring(lon, lat, step):
                distance = math.hypot((point["lon"] - lon) * m_lon, (point["lat"] - lat) * m_lat)
                if best is None or distance < best[1]:
                    best = (point, distance)
        return best if best is not None and best[1] <= max_metres else None

    def nearest_metres(self, lon: float, lat: float, max_metres: float = MAX_METRES) -> float | None:
        found = self.nearest(lon, lat, max_metres)
        return None if found is None else found[1]


def nearest_by_area(areas: Iterable[Mapping[str, Any]], points: Iterable[Mapping[str, Any]],
                    max_metres: float = MAX_METRES) -> dict[str, float | None]:
    """{geography_id: metres to the nearest point, or None beyond `max_metres`} for every area row ({geography_id,
    lon, lat})."""
    grid = Grid(points)
    return {area["geography_id"]: grid.nearest_metres(area["lon"], area["lat"], max_metres) for area in areas}
