/**
 * Planning controls over the Renovation layer (planning round 2, migration 143): conservation areas as a dashed
 * ink outline with the drawn zones' 6% tint (DESIGN.md "Zones stay zones"), householder Article 4 directions
 * dotted, from zoom 10. No hatch: on the map a hatch means only "fails a Must". The tiles carry names only.
 */
import type { FillLayerSpecification, LineLayerSpecification, VectorSourceSpecification } from "maplibre-gl";

import { RENOVATION_LAYER } from "./planning-trends";
import { withRelease } from "./release-url";
import type { ResolvedTheme } from "./ui-themes";

export const CONTROL_SOURCE_ID = "planning-controls";
export const CONSERVATION_FILL_LAYER = "planning-conservation-fill";
export const CONSERVATION_LINE_LAYER = "planning-conservation-line";
export const ARTICLE4_LINE_LAYER = "planning-article4-line";
export const CONTROL_LAYERS = [CONSERVATION_FILL_LAYER, CONSERVATION_LINE_LAYER, ARTICLE4_LINE_LAYER] as const;
export const CONTROL_MIN_ZOOM = 10;
const CONTROL_MAX_ZOOM = 14;
export const CONTROL_ATTRIBUTION = "Conservation areas and Article 4 directions: GLA, planning.data.gov.uk (OGL v3.0); contains OS data © Crown copyright and database right";
/** The theme's ink (globals.css --ink). */
const INK: Record<ResolvedTheme, string> = { day: "#22252c", night: "#f4f7fa" };

/** The outlines come with the Renovation layer only. */
export function showsPlanningControls(metricId: string): boolean {
  return metricId === RENOVATION_LAYER;
}

export function controlSource(origin: string, release?: string | null): VectorSourceSpecification {
  return {
    type: "vector",
    tiles: [withRelease(`${origin}/api/v1/tiles/planning-controls/{z}/{x}/{y}.pbf`, release)],
    minzoom: CONTROL_MIN_ZOOM,
    maxzoom: CONTROL_MAX_ZOOM,
    attribution: CONTROL_ATTRIBUTION,
  };
}

export function controlLayers(theme: ResolvedTheme): [FillLayerSpecification, LineLayerSpecification, LineLayerSpecification] {
  const ink = INK[theme];
  const width = ["interpolate", ["linear"], ["zoom"], CONTROL_MIN_ZOOM, 0.8, 14, 1.6] as unknown as number;
  return [
    { id: CONSERVATION_FILL_LAYER, type: "fill", source: CONTROL_SOURCE_ID, "source-layer": "conservation_areas",
      minzoom: CONTROL_MIN_ZOOM, paint: { "fill-color": ink, "fill-opacity": 0.06 } },
    { id: CONSERVATION_LINE_LAYER, type: "line", source: CONTROL_SOURCE_ID, "source-layer": "conservation_areas",
      minzoom: CONTROL_MIN_ZOOM, paint: { "line-color": ink, "line-opacity": 0.8, "line-width": width, "line-dasharray": [4, 2.5] } },
    { id: ARTICLE4_LINE_LAYER, type: "line", source: CONTROL_SOURCE_ID, "source-layer": "article4_areas",
      minzoom: CONTROL_MIN_ZOOM, layout: { "line-cap": "round" },
      paint: { "line-color": ink, "line-opacity": 0.8, "line-width": width, "line-dasharray": [0.5, 2.5] } },
  ];
}
