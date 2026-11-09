/**
 * What an area's or a sector's card says, from the same source as its page: the link preview
 * (opengraph-image.tsx) and the share images (share/[file]/route.tsx) draw the same facts.
 * null where the page would 404.
 */
import { areaTitle, friendlyTitle } from "./area-labels";
import { formatPerSquareMetre, indexScopeName, listPrice, monthLabel } from "./area-pages";
import { loadAreaPages, loadAreaTrail } from "./area-pages-data";
import type { AreaSummary, Carrier, GeographyId } from "./contracts";
import { fetchApi, serverArea, serverSector } from "./deployment";
import { getPriceTimeline } from "./fixtures";
import { formatMonth } from "./market";
import { formatPerArea } from "./money-format";
import type { CardInput } from "./og-card";
import { periodYearsBefore, priceChange } from "./price-change";
import { regionScope, scopeName } from "./scope-name";
import { formatRate, sectorFromParam, sectorHeadline, sectorTitle } from "./sector";

const TREND_YEARS = 5;
const SOURCE = "Sold prices: HM Land Registry · floor areas: EPC";

/** /area/<carrier>/<code>: a neighbourhood's own figures, or a borough's or MSOA's typical figure. */
export async function areaCardInput(carrier: string, code: string): Promise<CardInput | null> {
  if (!/^(lsoa|msoa|lad)$/.test(carrier) || !/^E\d{8}$/.test(code)) return null;
  const geography: GeographyId = `uk:${carrier as Carrier}:${code}`;
  return carrier === "lsoa" ? neighbourhoodCard(geography) : guideCard(geography);
}

/** A neighbourhood: the summary the full area page shows, and its own price history. */
async function neighbourhoodCard(geography: GeographyId): Promise<CardInput | null> {
  const area = await serverArea(geography);
  if (!area.known || !area.summary) return null;
  const name = areaTitle(area.summary.name, area.friendly).title ?? "Neighbourhood";
  const value = area.summary.value;
  const [trend, trail] = await Promise.all([fiveYearChange(geography, area.summary, area.mode === "real"), loadAreaTrail(geography)]);
  return {
    eyebrow: `Neighbourhood in ${scopeName(regionScope(trail[0]?.regionCode))}`,
    title: name,
    figure: value != null ? formatPerSquareMetre(value) : null,
    aside: trend,
    source: `${SOURCE} · ${monthLabel(area.summary.period)}`,
    demo: area.mode !== "real",
  };
}

/** A borough or MSOA: the guide's typical figure (the middle of its neighbourhoods). */
async function guideCard(geography: GeographyId): Promise<CardInput | null> {
  const loaded = await loadAreaPages(geography);
  const area = loaded?.index.byId.get(geography);
  if (!loaded || !area || area.carrier === "lsoa") return null;
  const price = listPrice(loaded.index, area);
  const region = indexScopeName(loaded.index);
  return {
    eyebrow: area.carrier === "lad" ? (region === "London" ? "London borough" : `Local authority in ${region}`) : `Neighbourhood group in ${region}`,
    title: friendlyTitle(area) ?? area.name,
    figure: price ? formatPerSquareMetre(price.value) : null,
    aside: price ? "typical, the middle of its neighbourhoods" : null,
    source: `${SOURCE} · ${monthLabel(loaded.index.data.periods["price-per-square-metre"] ?? null)}`,
    demo: loaded.mode !== "real",
  };
}

/** "+12.3% in 5 years", or null when either end is missing (never a guessed 0%). */
async function fiveYearChange(geography: GeographyId, latest: AreaSummary, real: boolean): Promise<string | null> {
  let timeline: AreaSummary[];
  if (!real) {
    timeline = getPriceTimeline(geography).filter((entry) => entry.period <= latest.period);
  } else {
    const base = periodYearsBefore(latest.period, TREND_YEARS);
    const earlier = base ? await fetchApi<{ summary: AreaSummary }>(
      `/api/v1/areas/${encodeURIComponent(geography)}?metric=price-per-square-metre&period=${base}`) : null;
    timeline = earlier?.body?.summary ? [earlier.body.summary, latest] : [latest];
  }
  const change = priceChange(timeline, TREND_YEARS);
  if (!change) return null;
  const sign = change.percent > 0 ? "+" : change.percent < 0 ? "−" : "";
  return `${sign}${Math.abs(change.percent).toFixed(1)}% in ${TREND_YEARS} years`;
}

/** /sector/<slug>: its median £/m² and last year's real change. */
export async function sectorCardInput(slug: string): Promise<CardInput | null> {
  const parsed = sectorFromParam(slug);
  if (!parsed) return null;
  const { mode, sector: value } = await serverSector(parsed.slug);
  if (!value) return null;
  const headline = sectorHeadline(value);
  return {
    eyebrow: `Postcode sector${value.sector.borough ? ` in ${value.sector.borough.name}` : ""}`,
    title: sectorTitle(value.sector),
    figure: headline.median !== null ? formatPerArea(headline.median) : null,
    aside: headline.realChange !== null ? `${formatRate(headline.realChange)} last year, after inflation` : null,
    source: `${SOURCE}${headline.periodEnd ? ` · to ${formatMonth(headline.periodEnd)}` : ""}`,
    demo: mode !== "real",
  };
}
