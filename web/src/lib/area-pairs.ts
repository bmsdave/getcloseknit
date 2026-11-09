/**
 * "<area> vs <area>" pages (docs/growth-2026-10/seo.md B7): two neighbouring councils of the same region side by
 * side on the same rows, from the same releases, with no winner column.
 *
 * - The pairs are the API's (GET /api/v1/area-pairs, migration 138): councils that share a border or face each
 *   other across water, never two regions' councils and never every pair of a region.
 * - One URL per pair, the names in A–Z order (/compare/hackney-vs-islington); the other order moves there (301).
 * - A pair page is indexable only when both sides have every row; otherwise it is noindex, follow and stays out
 *   of the sitemap (outside London the cycle lane, green land and air rows are London only, so those pairs are).
 *
 * Every figure is a tile of the area page (GET /areas/{id}/standouts) or the area's market by home type
 * (GET /areas/{id}/market-by-type): area figures only, never a home's value.
 */
import type { GeographyId } from "./contracts";
import type { AreaMarketResponse } from "./market";
import type { AreaStandouts, StandoutTile, StandoutTileId } from "./standouts";

export interface AreaPairSide { id: GeographyId; name: string }

export interface AreaPair {
  a: AreaPairSide;
  b: AreaPairSide;
  region: { code: string; name: string };
  acrossWater: boolean;
}

export interface AreaPairsResponse { schemaVersion: "area-pairs.v1"; pairs: AreaPair[] }

export const PAIR_BASE = "/compare";
const SEPARATOR = "-vs-";

/** "Kingston upon Thames" → "kingston-upon-thames", "St. Helens" → "st-helens", "King's Lynn…" → "kings-lynn…". */
export function nameSlug(name: string): string {
  return name.normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase()
    .replace(/['’]/g, "").replace(/&/g, " and ").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}

/** The pair's two sides in the URL's order: A–Z by slug. */
export function orderedSides(pair: Pick<AreaPair, "a" | "b">): [AreaPairSide, AreaPairSide] {
  return nameSlug(pair.a.name) <= nameSlug(pair.b.name) ? [pair.a, pair.b] : [pair.b, pair.a];
}

/** "hackney-vs-islington". */
export function pairSlug(pair: Pick<AreaPair, "a" | "b">): string {
  const [first, second] = orderedSides(pair);
  return `${nameSlug(first.name)}${SEPARATOR}${nameSlug(second.name)}`;
}

export function pairPath(pair: Pick<AreaPair, "a" | "b">): string {
  return `${PAIR_BASE}/${pairSlug(pair)}`;
}

/** The two name slugs of a pair URL's segment; null for anything else. */
export function splitPairSlug(segment: string): [string, string] | null {
  const parts = segment.split(SEPARATOR);
  if (parts.length !== 2 || !parts[0] || !parts[1]) return null;
  return [parts[0], parts[1]];
}

/**
 * The canonical path for a pair URL in another order or case (/compare/islington-vs-hackney →
 * /compare/hackney-vs-islington), null when it is already canonical or not a pair URL. Whether the pair exists
 * is the page's question (a 404), not this one's.
 */
export function canonicalPairPath(pathname: string): string | null {
  const match = /^\/compare\/([^/]+)\/?$/i.exec(pathname);
  if (!match) return null;
  let segment: string;
  try {
    segment = decodeURIComponent(match[1]).toLowerCase();
  } catch {
    return null;
  }
  const split = splitPairSlug(segment);
  if (!split) return null;
  const [x, y] = split;
  const canonical = `${PAIR_BASE}/${x <= y ? x : y}${SEPARATOR}${x <= y ? y : x}`;
  return canonical === pathname ? null : canonical;
}

/** The pair a canonical segment names, or null (unknown names, or not neighbours). */
export function findPair(pairs: readonly AreaPair[], segment: string): AreaPair | null {
  return pairs.find((pair) => pairSlug(pair) === segment) ?? null;
}

/** The other pairs of either side, A–Z, for "Compare next". */
export function relatedPairs(pairs: readonly AreaPair[], pair: AreaPair, limit = 4): AreaPair[] {
  const ids = new Set([pair.a.id, pair.b.id]);
  return pairs.filter((other) => other !== pair && (ids.has(other.a.id) || ids.has(other.b.id)))
    .sort((x, y) => pairSlug(x).localeCompare(pairSlug(y))).slice(0, limit);
}

// ---- the rows --------------------------------------------------------------------------------------------

export interface PairSideData {
  standouts: AreaStandouts | null;
  market: AreaMarketResponse | null;
}

export interface PairCell {
  text: string;
  /** The figure's second line ("down 0.8%", "14 Outstanding", "more crime than 77%"). */
  detail: string | null;
  /** 0–1 against the larger of the two, for a satin bar; null: no bar. */
  bar: number | null;
}

export type PairRowId = "price" | "types" | "crime" | "schools" | "primaries" | "station" | "green" | "noise" | "air" | "cycling";

export interface PairRow {
  id: PairRowId;
  label: string;
  /** The right-hand column: what the figures are. */
  frame: string;
  cells: [PairCell | null, PairCell | null];
}

interface Figure { text: string; detail: string | null; value: number | null }

const tile = (side: PairSideData, id: StandoutTileId): StandoutTile | null => {
  const found = side.standouts?.tiles.find((entry) => entry.id === id);
  return found?.available && found.display ? found : null;
};

function trendWords(trend: StandoutTile["trend"]): string | null {
  if (!trend || !Number.isFinite(trend.percent)) return null;
  const size = Math.abs(trend.percent).toFixed(1);
  const span = trend.years === 1 ? "a year" : `in ${trend.years} years`;
  return trend.percent === 0 ? `level over ${span}` : `${trend.percent > 0 ? "up" : "down"} ${size}% ${span}`;
}

/** "£535k", "£1.2m": a typical price, rounded as the area pages round them. */
export function shortPounds(value: number): string {
  if (value >= 1_000_000) return `£${(value / 1_000_000).toFixed(value >= 10_000_000 ? 0 : 1).replace(/\.0$/, "")}m`;
  return `£${Math.round(value / 1000)}k`;
}

const median = (side: PairSideData, type: "F" | "T") =>
  side.market?.available ? side.market.byType.find((stats) => stats.propertyType === type && stats.sales > 0)?.medianPrice ?? null : null;

const ROWS: readonly { id: PairRowId; label: string; frame: string; figure: (side: PairSideData) => Figure | null }[] = [
  { id: "price", label: "Price per m²", frame: "middle of its neighbourhoods", figure: (side) => {
    const found = tile(side, "price");
    return found ? { text: found.display!, detail: trendWords(found.trend), value: found.value } : null;
  } },
  { id: "types", label: "Typical flat · terraced", frame: "median sale, last 12 months", figure: (side) => {
    const flat = median(side, "F"), terraced = median(side, "T");
    return flat === null || terraced === null ? null : { text: `${shortPounds(flat)} · ${shortPounds(terraced)}`, detail: null, value: null };
  } },
  { id: "crime", label: "Crime per 1,000 a year", frame: "recorded by the police", figure: (side) => {
    const found = tile(side, "safety");
    return found && found.value !== null ? { text: found.value.toFixed(found.value >= 100 ? 0 : 1), detail: found.display!.toLowerCase(), value: found.value } : null;
  } },
  { id: "schools", label: "State schools", frame: "inside each boundary", figure: (side) => {
    const found = tile(side, "schools");
    return found && found.value !== null ? { text: String(found.value), detail: found.detail, value: found.value } : null;
  } },
  { id: "primaries", label: "Primaries nearby", frame: "of the region's councils", figure: (side) => {
    const found = tile(side, "schools");
    return found && found.standing !== null ? { text: `Stronger than in ${found.standing}%`, detail: null, value: found.standing } : null;
  } },
  { id: "station", label: "Station walk", frame: "typical walk", figure: (side) => {
    const found = tile(side, "station-walk");
    return found ? { text: found.display!, detail: null, value: found.value } : null;
  } },
  { id: "green", label: "Green land", frame: "typical neighbourhood", figure: (side) => {
    const found = tile(side, "nature");
    return found ? { text: found.display!, detail: null, value: found.value } : null;
  } },
  { id: "noise", label: "Homes over 55 dB", frame: "road or rail", figure: (side) => {
    const found = tile(side, "noise");
    return found ? { text: found.display!, detail: null, value: found.value } : null;
  } },
  { id: "air", label: "Air, NO₂", frame: "typical neighbourhood", figure: (side) => {
    const found = tile(side, "air");
    return found ? { text: found.display!, detail: null, value: null } : null;
  } },
  { id: "cycling", label: "Cycle lanes", frame: "protected, in the council's area", figure: (side) => {
    const found = tile(side, "cycling");
    return found ? { text: found.display!, detail: null, value: found.value } : null;
  } },
];

export const PAIR_ROW_IDS: readonly PairRowId[] = ROWS.map((row) => row.id);

/** Every row, in order, each side's cell or null where that side has no figure. */
export function pairRows(first: PairSideData, second: PairSideData): PairRow[] {
  return ROWS.map((row) => {
    const figures = [row.figure(first), row.figure(second)] as const;
    const values = figures.map((figure) => figure?.value ?? null);
    const max = Math.max(0, ...values.filter((value): value is number => value !== null));
    const cells = figures.map((figure, index) => figure && {
      text: figure.text, detail: figure.detail,
      bar: values[index] !== null && max > 0 ? Math.max(0.04, values[index]! / max) : null,
    }) as [PairCell | null, PairCell | null];
    return { id: row.id, label: row.label, frame: row.frame, cells };
  });
}

/** The indexability rule: both sides have every row. */
export function pairComplete(rows: readonly PairRow[]): boolean {
  return rows.length === ROWS.length && rows.every((row) => row.cells[0] !== null && row.cells[1] !== null);
}

/**
 * The answer line under the H1, from the pair's own figures: who costs more per m² and records more crime, then
 * who has more state schools. Null when a side lacks those figures.
 */
export function pairLead(names: readonly [string, string], first: PairSideData, second: PairSideData): string | null {
  const price = [tile(first, "price"), tile(second, "price")];
  const crime = [tile(first, "safety"), tile(second, "safety")];
  const schools = [tile(first, "schools"), tile(second, "schools")];
  const value = (entry: StandoutTile | null) => entry?.value ?? null;
  const parts: string[] = [];
  const [p0, p1] = price.map(value);
  const [c0, c1] = crime.map(value);
  if (p0 !== null && p1 !== null && price[0]!.display !== price[1]!.display) {
    const hi = p0 > p1 ? 0 : 1;
    let sentence = `${names[hi]} costs more per m² (${price[hi]!.display!.replace("/m²", "")} against ${price[1 - hi]!.display!.replace("/m²", "")})`;
    if (c0 !== null && c1 !== null && c0 !== c1) {
      const more = c0 > c1 ? 0 : 1;
      const words = `records more crime (${crime[more]!.value!.toFixed(crime[more]!.value! >= 100 ? 0 : 1)} against ${crime[1 - more]!.value!.toFixed(crime[1 - more]!.value! >= 100 ? 0 : 1)} per 1,000 a year)`;
      sentence += more === hi ? ` and ${words}` : `; ${names[more]} ${words}`;
    }
    parts.push(`${sentence}.`);
  }
  const [s0, s1] = schools.map(value);
  if (s0 !== null && s1 !== null && s0 !== s1) {
    const more = s0 > s1 ? 0 : 1;
    parts.push(`${names[more]} has more state schools (${schools[more]!.value} against ${schools[1 - more]!.value}).`);
  }
  return parts.length ? parts.join(" ") : null;
}
