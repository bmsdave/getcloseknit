/**
 * The reach map on MapLibre (docs/reach-map.md §5): one fill on the LSOA tiles, a veil over whatever colours the map, its
 * opacity read from feature-state. The expression is set once: a feature-state expression counts as data-driven, so a
 * setPaintProperty on it would rebuild the layer's tiles. A slider move only writes the areas that changed.
 */
import type { FillLayerSpecification, Map as MapLibreMap, PointLike } from "maplibre-gl";

import { ensureAreaTileSource, featureAreaId, type AreaTiles } from "./area-tiles";
import { LONDON_BBOX } from "./map-coverage";
import { noDataColour } from "./no-data";
import { reachDelta } from "./reach";
import type { ResolvedTheme } from "./ui-themes";

export const REACH_MASK_LAYER = "reach-mask";
export const REACH_MASK_MIN_ZOOM = 8;
/** Over the limit, or outside London. */
export const REACH_VEIL = 0.72;
/** Over the limit in a National Rail-only area: it may still be in reach. */
export const REACH_VEIL_LOW = 0.36;

export function reachMaskLayer(source: string, theme: ResolvedTheme): FillLayerSpecification {
  return {
    id: REACH_MASK_LAYER, type: "fill", source, "source-layer": "lsoa", minzoom: REACH_MASK_MIN_ZOOM,
    paint: {
      "fill-color": noDataColour(theme),
      // Absent state reads as out of reach, so areas outside the matrix stay veiled.
      "fill-opacity": ["case",
        ["boolean", ["feature-state", "reachIn"], false], 0,
        ["boolean", ["feature-state", "reachLow"], false], REACH_VEIL_LOW,
        REACH_VEIL],
      "fill-antialias": false,
    },
  };
}

/** The mask on the map, above the area fills and their edges (`before`: map-controller/paint.ts fillBeforeLayer), under the streets. */
export function mountReachMask(map: MapLibreMap, tiles: AreaTiles, theme: ResolvedTheme, before?: string) {
  const source = ensureAreaTileSource(map, tiles, "lsoa");
  if (!map.getLayer(REACH_MASK_LAYER)) map.addLayer(reachMaskLayer(source, theme), before);
}

export function unmountReachMask(map: MapLibreMap) {
  if (map.getLayer(REACH_MASK_LAYER)) map.removeLayer(REACH_MASK_LAYER);
}

/** A constant colour: this does not relayout. */
export function applyReachTheme(map: MapLibreMap, theme: ResolvedTheme) {
  if (map.getLayer(REACH_MASK_LAYER)) map.setPaintProperty(REACH_MASK_LAYER, "fill-color", noDataColour(theme));
}

/** outside: past the order; `id` is the area tapped when there is one (England's matrix may hold it). */
export type ReachPinResult = { kind: "pin"; id: string } | { kind: "outside"; id?: string } | { kind: "again" } | { kind: "zoom" };

type PinMap = {
  getZoom(): number;
  project(lngLat: [number, number]): PointLike;
  queryRenderedFeatures(point: PointLike, options: { layers: string[] }): { id?: string | number; source?: string; sourceLayer?: string }[];
  once(event: "idle", listener: () => void): unknown;
  triggerRepaint(): void;
};

/**
 * The tap becomes the LSOA under it, here in the browser. Tiles still loading: it waits for idle and looks once more.
 * Still nothing: "again" inside London's box (tiles that did not arrive), "outside" past it.
 */
export async function resolveReachPin(map: PinMap, tap: [number, number], order: ReadonlySet<string>): Promise<ReachPinResult> {
  if (map.getZoom() < REACH_MASK_MIN_ZOOM) return { kind: "zoom" };
  const look = () => {
    const hit = map.queryRenderedFeatures(map.project(tap), { layers: [REACH_MASK_LAYER] })[0];
    return hit ? featureAreaId(hit) : undefined;
  };
  let id = look();
  if (id === undefined) {
    await new Promise<void>((resolve) => {
      map.once("idle", () => resolve());
      map.triggerRepaint();
    });
    id = look();
  }
  if (typeof id === "string") return order.has(id) ? { kind: "pin", id } : { kind: "outside", id };
  const [west, south, east, north] = LONDON_BBOX;
  return tap[0] >= west && tap[0] <= east && tap[1] >= south && tap[1] <= north ? { kind: "again" } : { kind: "outside" };
}

export interface ReachPainter {
  /** Paints `combined` at `limit`, at most once a frame, writing only the areas that changed. */
  show(combined: Uint8Array, limit: number): void;
  /** The National Rail-only areas' lighter veil: once per meta load. */
  markLow(indexes: readonly number[]): void;
  /** A style reload lost the states: everything again. */
  rewrite(): void;
  /** Reach closed: every area's state goes. */
  clear(): void;
}

const frames = {
  request: (callback: () => void) => requestAnimationFrame(callback) as unknown,
  cancel: (handle: unknown) => cancelAnimationFrame(handle as number),
};

export function createReachPainter(order: readonly string[], write: (id: string, state: Record<string, unknown>) => void, frame: {
  request(callback: () => void): unknown;
  cancel(handle: unknown): void;
} = frames): ReachPainter {
  let shown: { combined: Uint8Array; limit: number } | null = null;
  let wanted: { combined: Uint8Array; limit: number } | null = null;
  let low: readonly number[] = [];
  let pending: unknown = null;
  const flush = () => {
    pending = null;
    if (!wanted) return;
    const delta = reachDelta(wanted.combined, shown?.limit ?? 0, wanted.limit, shown?.combined ?? null);
    for (const index of delta.in) write(order[index], { reachIn: true });
    for (const index of delta.out) write(order[index], { reachIn: false });
    shown = wanted;
  };
  const schedule = () => { pending ??= frame.request(flush); };
  return {
    show(combined, limit) {
      wanted = { combined, limit };
      schedule();
    },
    markLow(indexes) {
      for (const index of low) write(order[index], { reachLow: false });
      low = indexes;
      for (const index of low) write(order[index], { reachLow: true });
    },
    rewrite() {
      for (const index of low) write(order[index], { reachLow: true });
      shown = null;
      schedule();
    },
    clear() {
      if (pending !== null) frame.cancel(pending);
      pending = null;
      shown = wanted = null;
      for (const id of order) write(id, { reachIn: false, reachLow: false });
    },
  };
}
