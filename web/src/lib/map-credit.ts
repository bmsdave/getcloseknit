/**
 * MapLibre opens a compact credit expanded and folds it on the first drag. A map that never pans (the property
 * page's mini map) would keep it open over a quarter of the map, so it starts folded as the (i); a tap opens it.
 * True once the credit is compact (MapLibre makes it so when its first attribution arrives), so the caller can stop.
 */
export function collapseCredit(map: { getContainer(): HTMLElement }): boolean {
  const credit = map.getContainer().querySelector(".maplibregl-ctrl-attrib.maplibregl-compact");
  credit?.classList.remove("maplibregl-compact-show");
  return Boolean(credit);
}
