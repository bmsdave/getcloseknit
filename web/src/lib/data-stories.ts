/**
 * Data stories (/stories/{slug}): one question, London's areas (MSOAs) ranked by one served map layer, every borough,
 * a method note, sources and licences, a CSV of every area and JSON-LD (Article + Dataset). Pure: the page and the CSV
 * route load the region's value pack (lib/data-stories-data.ts) and call buildStory; tests/data-stories.test.ts checks it.
 * No figure is typed here: every number comes from the pack.
 */
import { areaDisplayName } from "./area-labels";
import { areaPath, median, monthLabel, type HierarchyArea } from "./area-pages";
import type { GeographyId, MetricId, ValuePackEntry } from "./contracts";
import { jsonLd, publisherRef } from "./seo";
import { STORY_SLUGS, storyCsvPath, storyPath, type StorySlug } from "./story-slugs";

export { STORY_SLUGS, STORIES_PATH, storyCsvPath, storyPath, type StorySlug } from "./story-slugs";

export interface StorySource { name: string; url: string; licence: string; licenceUrl: string; attribution: string }

export interface DataStory {
  slug: StorySlug;
  /** The served map layer (an LSOA value pack). */
  metric: MetricId;
  title: string;
  /** The list's heading on the page ("Quietest 20 areas"). */
  topHeading: string;
  /** The knit icon on the Guide's card. */
  icon: string;
  /** The meta description and the Dataset's description. */
  description: string;
  /** Which end comes first: the quietest (asc), the greenest (desc). */
  order: "asc" | "desc";
  /** home-share: homes over 55 dB over homes (each neighbourhood weighted by its homes); middle: the median neighbourhood. */
  rollup: "home-share" | "middle";
  /** The list's column and the CSV's value column. */
  column: string;
  csvColumn: string;
  format: (value: number) => string;
  /** The key line's test, and its column in the borough table. */
  meets: (value: number) => boolean;
  meetsColumn: string;
  lead: (meeting: number, ranked: number, top: StoryRow) => string;
  /** The source's period as a year ("2022") or a month ("October 2026"). */
  periodStyle: "year" | "month";
  sourceShort: string;
  method: readonly string[];
  sources: readonly StorySource[];
  /** The day the story was first published (Article datePublished). */
  published: string;
}

/** Rows on the page; the CSV has every area. */
export const STORY_TOP = 20;

const OGL = { licence: "Open Government Licence v3.0", licenceUrl: "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/" };
const ODBL = { licence: "Open Database Licence 1.0", licenceUrl: "https://opendatacommons.org/licenses/odbl/1-0/" };
const COPERNICUS = { licence: "Copernicus Sentinel data terms (free, full and open)", licenceUrl: "https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice" };

const share = (value: number) => `${value < 10 ? value.toFixed(1) : Math.round(value)}%`;
const areasOf = (count: number, total: number) => `${count.toLocaleString("en-GB")} of London's ${total.toLocaleString("en-GB")} areas`;

export const DATA_STORIES: Record<StorySlug, DataStory> = {
  "quiet-areas": {
    slug: "quiet-areas",
    metric: "noise",
    title: "London's quietest areas",
    topHeading: `Quietest ${STORY_TOP} areas`,
    icon: "noise",
    description: "London's areas ranked by the share of homes where road, rail or aircraft noise reaches 55 dB or more, with every borough and a CSV.",
    order: "asc",
    rollup: "home-share",
    column: "Homes at 55 dB+",
    csvColumn: "homes_at_55db_pct",
    format: share,
    meets: (value) => value < 25,
    meetsColumn: "Areas under 25%",
    lead: (meeting, ranked, top) => `In ${areasOf(meeting, ranked)} fewer than 1 home in 4 is exposed to road, rail or aircraft noise of 55 dB or more. The quietest is ${top.name} in ${top.borough}.`,
    periodStyle: "year",
    sourceShort: "Defra strategic noise mapping",
    method: [
      "Defra's strategic noise maps give road, rail and aircraft noise as a yearly average (Lden). We read them at every home and count the homes at 55 dB or more, the level from which the Environmental Noise Directive asks for exposure to be reported.",
      "An area's figure is its homes at 55 dB or more over all its homes, so a neighbourhood with more homes counts for more. A borough's is the same over all its homes.",
      "Modelled, not measured. Levels under 40 dB are not mapped.",
    ],
    sources: [{
      name: "Defra strategic noise mapping, Round 4 (2022)", url: "https://environment.data.gov.uk/dataset/562c9d56-7c2d-4d42-83bb-578d6e97a517", ...OGL,
      attribution: "Contains public sector information licensed under the Open Government Licence v3.0.",
    }],
    published: "2026-10-30",
  },
  "greenest-areas": {
    slug: "greenest-areas",
    metric: "nature-score",
    title: "London's greenest areas",
    topHeading: `Greenest ${STORY_TOP} areas`,
    icon: "tree",
    description: "London's areas ranked by green land, street trees and nearby nature reserves, with every borough and a CSV.",
    order: "desc",
    rollup: "middle",
    column: "Green & trees rank (of 100)",
    csvColumn: "green_and_trees_rank",
    format: (value) => `${Math.round(value)}`,
    meets: (value) => value >= 75,
    meetsColumn: "Areas in the greenest quarter",
    lead: (meeting, ranked, top) => `${areasOf(meeting, ranked)} sit in the greenest quarter of London's neighbourhoods. The greenest is ${top.name} in ${top.borough}.`,
    periodStyle: "year",
    sourceShort: "Sentinel-2, GLA street trees, Natural England",
    method: [
      "Green & trees ranks each London neighbourhood from 0 to 100 on three things measured the same way everywhere: the share of its land that is green from the satellite in summer 2025, council and TfL street trees per hectare, and how close the nearest Local Nature Reserve or SSSI is.",
      "An area's rank is the middle of its neighbourhoods' ranks; a borough's is the middle of all its neighbourhoods. 100 is the greenest.",
      "The satellite counts gardens and green roofs as well as parks and says nothing about access. Street trees are public trees only.",
    ],
    sources: [
      { name: "Sentinel-2 L2A (2025)", url: "https://registry.opendata.aws/sentinel-2-l2a-cogs/", ...COPERNICUS,
        attribution: "Contains modified Copernicus Sentinel data (2025), processed by Close Knit from Sentinel-2 L2A (Earth Search on AWS)." },
      { name: "GLA Local Authority Maintained Trees (Nov 2025)", url: "https://data.london.gov.uk/dataset/local-authority-maintained-trees", ...OGL,
        attribution: "Greater London Authority, London Datastore: Local Authority Maintained Trees (Nov 2025). Contains public sector information licensed under the Open Government Licence v3.0." },
      { name: "Natural England Local Nature Reserves and SSSIs", url: "https://naturalengland-defra.opendata.arcgis.com/", ...OGL,
        attribution: "© Natural England copyright. Contains Ordnance Survey data © Crown copyright and database right 2026." },
    ],
    published: "2026-10-30",
  },
  "station-minutes": {
    slug: "station-minutes",
    metric: "station-access",
    title: "Minutes to a station in London",
    topHeading: `Closest ${STORY_TOP} areas to a station`,
    icon: "tube",
    description: "London's areas ranked by the typical walk from home to a rail, Underground, DLR or tram station, with every borough and a CSV.",
    order: "asc",
    rollup: "middle",
    column: "Walk to a station",
    csvColumn: "walk_minutes",
    format: (value) => `${value.toFixed(1)} min`,
    meets: (value) => value <= 10,
    meetsColumn: "Areas within 10 min",
    lead: (meeting, ranked, top) => `In ${areasOf(meeting, ranked)} the typical home is a 10-minute walk or less from a station. The closest is ${top.name} in ${top.borough}.`,
    periodStyle: "month",
    sourceShort: "OpenStreetMap",
    method: [
      "For every home we walk the mapped paths and streets to the nearest rail, Underground, Overground, DLR or tram station entrance at 4.8 km/h. Each neighbourhood's figure is the middle of its homes' walks.",
      "An area's figure is the middle of its neighbourhoods'; a borough's is the middle of all its neighbourhoods.",
      "Network distance, not a straight line. Lifts, stairs and crossings are not timed.",
    ],
    sources: [{
      name: "OpenStreetMap (Geofabrik England extract)", url: "https://www.openstreetmap.org/copyright", ...ODBL,
      attribution: "© OpenStreetMap contributors. Contains OS data © Crown copyright and database right 2026 (OS Open UPRN).",
    }],
    published: "2026-10-30",
  },
};

export function storyBySlug(slug: string): DataStory | null {
  return (STORY_SLUGS as readonly string[]).includes(slug) ? DATA_STORIES[slug as StorySlug] : null;
}


export interface StoryRow {
  rank: number;
  geographyId: GeographyId;
  href: string;
  name: string;
  officialName: string;
  boroughId: GeographyId | null;
  borough: string;
  value: number;
  neighbourhoods: number;
  /** Homes behind the figure, when the pack counts them. */
  homes: number | null;
}

export interface BoroughRow { geographyId: GeographyId; href: string; name: string; value: number; meeting: number; areas: number }

export interface BuiltStory {
  /** Every London area with a figure, ranked. */
  rows: StoryRow[];
  boroughs: BoroughRow[];
  /** Areas meeting the story's test (the key line). */
  meeting: number;
  lead: string | null;
}

type Figure = { value: number; neighbourhoods: number; homes: number | null };

/** One area's figure from its neighbourhoods' entries. */
export function rollUp(story: DataStory, entries: readonly ValuePackEntry[]): Figure | null {
  const valued = entries.filter((entry): entry is ValuePackEntry & { value: number } => entry.value != null);
  if (valued.length === 0) return null;
  const counted = valued.filter((entry) => (entry.sampleCount ?? 0) > 0);
  const homes = counted.length ? counted.reduce((sum, entry) => sum + entry.sampleCount!, 0) : null;
  if (story.rollup === "home-share" && counted.length === valued.length && homes) {
    const value = counted.reduce((sum, entry) => sum + entry.value * entry.sampleCount!, 0) / homes;
    return { value, neighbourhoods: valued.length, homes };
  }
  return { value: median(valued.map((entry) => entry.value))!, neighbourhoods: valued.length, homes };
}

const name = (area: HierarchyArea) => areaDisplayName(area) ?? area.name;

/** The story's end first; the sort is stable, so equal figures keep the order they came in. */
function ordered<T extends { value: number }>(story: DataStory, items: T[]): T[] {
  const sign = story.order === "desc" ? -1 : 1;
  return [...items].sort((a, b) => sign * (a.value - b.value));
}

/** Equal figures share a rank ("1, 1, 3"), compared at the precision shown. */
function rank<T extends { value: number }>(story: DataStory, items: T[]): (T & { rank: number })[] {
  const sorted = ordered(story, items);
  let previous: { shown: string; rank: number } | null = null;
  return sorted.map((item, position) => {
    const shown = story.format(item.value);
    const rankNow: number = previous && previous.shown === shown ? previous.rank : position + 1;
    previous = { shown, rank: rankNow };
    return { ...item, rank: rankNow };
  });
}

/** London's areas and boroughs from the region's tree (LAD › MSOA › LSOA) and the layer's LSOA entries. */
export function buildStory(story: DataStory, areas: readonly HierarchyArea[], entries: readonly ValuePackEntry[]): BuiltStory {
  const byId = new Map(areas.map((area) => [area.geographyId, area]));
  const values = new Map(entries.map((entry) => [entry.geographyId, entry]));
  const children = new Map<GeographyId, HierarchyArea[]>();
  for (const area of areas) {
    if (!area.parentId) continue;
    const list = children.get(area.parentId) ?? [];
    list.push(area);
    children.set(area.parentId, list);
  }
  const lsoasOf = (id: GeographyId): ValuePackEntry[] => (children.get(id) ?? []).flatMap((child) =>
    child.carrier === "lsoa" ? (values.get(child.geographyId) ? [values.get(child.geographyId)!] : []) : lsoasOf(child.geographyId));
  const scored = areas.filter((area) => area.carrier === "msoa").flatMap((area) => {
    const figure = rollUp(story, lsoasOf(area.geographyId));
    if (!figure) return [];
    const borough = area.parentId ? byId.get(area.parentId) ?? null : null;
    return [{
      geographyId: area.geographyId, href: areaPath(area), name: name(area), officialName: area.name,
      boroughId: borough?.geographyId ?? null, borough: borough ? name(borough) : "", ...figure,
    }];
  });
  const rows = rank(story, scored.sort((a, b) => a.name.localeCompare(b.name, "en-GB")));
  const boroughs = ordered(story, areas.filter((area) => area.carrier === "lad").flatMap((borough) => {
    const figure = rollUp(story, lsoasOf(borough.geographyId));
    if (!figure) return [];
    const inside = rows.filter((row) => row.boroughId === borough.geographyId);
    return [{
      geographyId: borough.geographyId, href: areaPath(borough), name: name(borough), value: figure.value,
      meeting: inside.filter((row) => story.meets(row.value)).length, areas: inside.length,
    }];
  }));
  const meeting = rows.filter((row) => story.meets(row.value)).length;
  return { rows, boroughs, meeting, lead: rows.length ? story.lead(meeting, rows.length, rows[0]) : null };
}

/** The source period in words: "2022" or "October 2026". */
export function storyPeriod(story: DataStory, period: string | null): string | null {
  if (!period) return null;
  return story.periodStyle === "year" ? period.slice(0, 4) : monthLabel(period);
}

/** "29 October 2026" from "2026-10-29". */
export function dayLabel(day: string): string {
  const [year, month, date] = day.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, date)).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
}

const csvField = (value: string | number | null) => {
  const text = value === null ? "" : String(value);
  return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
};

/**
 * Every area with a figure, ranked, under "#" lines naming the story, its date, sources and licences (so a copied file
 * stays attributed; read it with comment="#"). Values to one decimal.
 */
export function storyCsv(story: DataStory, built: BuiltStory, meta: { origin: string; day: string | null; period: string | null; demo: boolean }): string {
  const notes = [
    `${story.title} · Close Knit · ${meta.origin}${storyPath(story.slug)}`,
    ...(meta.day ? [`Data as of ${meta.day}${meta.period ? ` · source period ${meta.period}` : ""}`] : []),
    ...(meta.demo ? ["Demo data: illustrative, not for decisions"] : []),
    ...story.sources.map((source) => `Source: ${source.name} · ${source.licence} · ${source.attribution}`),
  ].map((line) => `# ${line}`);
  const header = ["rank", "area_code", "area_name", "ons_name", "borough_code", "borough", story.csvColumn, "neighbourhoods", "homes"];
  const lines = built.rows.map((row) => [
    row.rank, row.geographyId.split(":")[2], row.name, row.officialName, row.boroughId?.split(":")[2] ?? "", row.borough,
    Math.round(row.value * 10) / 10, row.neighbourhoods, row.homes,
  ].map(csvField).join(","));
  return [...notes, header.join(","), ...lines].join("\n") + "\n";
}

/** Article + Dataset (with the CSV as its distribution) for one story page. */
export function storyJsonLd(origin: string, story: DataStory, meta: { day: string | null; period: string | null; areas: number }): string {
  const url = `${origin}${storyPath(story.slug)}`;
  const dates = { datePublished: story.published, ...(meta.day ? { dateModified: meta.day } : {}) };
  return jsonLd({
    "@graph": [
      {
        "@type": "Article", "@id": `${url}#article`, headline: story.title, description: story.description, url, ...dates,
        mainEntityOfPage: { "@type": "WebPage", "@id": url }, inLanguage: "en-GB",
        author: publisherRef(origin), publisher: publisherRef(origin),
        isPartOf: { "@type": "WebSite", "@id": `${origin}/#website`, url: `${origin}/` },
        about: { "@id": `${url}#dataset` },
      },
      {
        "@type": "Dataset", "@id": `${url}#dataset`, name: story.title, description: story.description, url, ...dates,
        creator: publisherRef(origin), publisher: publisherRef(origin), isAccessibleForFree: true,
        license: story.sources.map((source) => source.licenceUrl).filter((link, i, all) => all.indexOf(link) === i),
        isBasedOn: story.sources.map((source) => source.url),
        creditText: story.sources.map((source) => source.attribution).join(" "),
        spatialCoverage: { "@type": "Place", name: "London" },
        ...(meta.period ? { temporalCoverage: meta.period } : {}),
        variableMeasured: story.column,
        size: `${meta.areas} areas`,
        distribution: { "@type": "DataDownload", encodingFormat: "text/csv", contentUrl: `${origin}${storyCsvPath(story.slug)}` },
      },
    ],
  });
}
