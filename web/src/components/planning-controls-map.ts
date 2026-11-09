/**
 * Conservation areas and Article 4 directions over the Renovation layer (lib/map-planning-controls.ts): adds the
 * source and layers once, shows or hides them with the layer, and repaints them for the theme.
 */
import type { Map as MapLibreMap } from "maplibre-gl";

import { CONTROL_LAYERS, CONTROL_SOURCE_ID, controlLayers, controlSource } from "@/lib/map-planning-controls";
import { mapRelease } from "@/lib/release-url";
import { resolvedUiTheme } from "@/lib/ui-themes";

/** The outlines over the area fill, under the basemap's labels (`before`). */
export function applyPlanningControls(map: MapLibreMap, on: boolean, before: string | undefined) {
  if (!on && !map.getLayer(CONTROL_LAYERS[0])) return;
  if (!map.getSource(CONTROL_SOURCE_ID)) map.addSource(CONTROL_SOURCE_ID, controlSource(window.location.origin, mapRelease(map)));
  if (!map.getLayer(CONTROL_LAYERS[0])) {
    for (const layer of controlLayers(resolvedUiTheme())) map.addLayer(layer, before);
  }
  for (const id of CONTROL_LAYERS) map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
}

/** Day or night ink, once they are on the map. */
export function restylePlanningControls(map: MapLibreMap) {
  if (!map.getLayer(CONTROL_LAYERS[0])) return;
  const [fill, conservation, article4] = controlLayers(resolvedUiTheme());
  map.setPaintProperty(fill.id, "fill-color", fill.paint?.["fill-color"] as string);
  map.setPaintProperty(conservation.id, "line-color", conservation.paint?.["line-color"] as string);
  map.setPaintProperty(article4.id, "line-color", article4.paint?.["line-color"] as string);
}
