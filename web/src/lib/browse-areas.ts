/**
 * The home page's Browse areas links (SEO board item 4): every region the data serves, every London borough,
 * and the London areas with the most recorded sales. Plain links in the server HTML, so the area tree is
 * reachable from the home page and not only from the sitemap. Pure: the page loads, this decides.
 */
import { areaDisplayName, plainPlaceName } from "./area-labels";
import { areaPath, englandRegions, regionPath, type AreaIndex, type HierarchyArea } from "./area-pages";
import type { GeographyId } from "./contracts";
import { LONDON_REGION } from "./scope-name";

export interface BrowseLink {
  href: string;
  label: string;
}

export interface BrowseAreas {
  regions: BrowseLink[];
  boroughs: BrowseLink[];
  /** London areas (MSOAs) with the most sales behind their price, one per borough; empty without sales counts. */
  busiest: BrowseLink[];
  /** Every local authority the data serves, for the "All N councils" link. */
  councils: number;
}

/** How many of the busiest areas the module lists. */
export const BUSIEST_AREAS = 10;

/**
 * The London areas (MSOAs) with the most recorded sales behind their £/m² (the sum of their neighbourhoods'
 * own sales; a neighbourhood that borrows a wider area's figure adds none), at most one per borough so one
 * busy borough never fills the list. Ties go by name.
 */
export function busiestAreas(index: AreaIndex, limit = BUSIEST_AREAS): { area: HierarchyArea; sales: number }[] {
  const sales = new Map<GeographyId, number>();
  for (const area of index.data.areas) {
    if (area.carrier !== "lsoa" || !area.parentId) continue;
    const entry = index.values["price-per-square-metre"].get(area.geographyId);
    if (!entry || entry.quality === "fallback" || !entry.sampleCount) continue;
    sales.set(area.parentId, (sales.get(area.parentId) ?? 0) + entry.sampleCount);
  }
  const ranked = [...sales.entries()]
    .flatMap(([id, count]) => {
      const area = index.byId.get(id);
      return area?.carrier === "msoa" ? [{ area, sales: count }] : [];
    })
    .sort((a, b) => b.sales - a.sales || a.area.name.localeCompare(b.area.name, "en-GB"));
  const boroughs = new Set<GeographyId | null>();
  const picked: { area: HierarchyArea; sales: number }[] = [];
  for (const entry of ranked) {
    if (boroughs.has(entry.area.parentId)) continue;
    boroughs.add(entry.area.parentId);
    picked.push(entry);
    if (picked.length === limit) break;
  }
  return picked;
}

/** The module's links: regions in ONS order (London first as the site's home), London's boroughs A–Z, the busiest areas. */
export function browseAreas(boroughs: readonly HierarchyArea[], london: AreaIndex | null): BrowseAreas {
  const regions = englandRegions(boroughs);
  const londonRegion = regions.find(({ region }) => region.code === LONDON_REGION);
  const ordered = londonRegion ? [londonRegion, ...regions.filter((entry) => entry !== londonRegion)] : regions;
  return {
    regions: ordered.map(({ region, boroughs: inside }) => ({
      href: regionPath(region),
      label: region.code === LONDON_REGION ? `London · ${inside.length} boroughs` : region.name,
    })),
    boroughs: (londonRegion?.boroughs ?? []).map((borough) => ({
      href: areaPath(borough), label: plainPlaceName(borough.name) ?? borough.name,
    })),
    busiest: london ? busiestAreas(london).map(({ area }) => ({ href: areaPath(area), label: areaDisplayName(area) ?? area.name })) : [],
    councils: regions.reduce((sum, entry) => sum + entry.boroughs.length, 0),
  };
}
