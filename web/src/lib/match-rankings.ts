/**
 * Rankings made by My match (docs/growth-2026-10/seo.md B3): a fixed, ordered list of criteria scored by POST
 * /api/v1/matches over London's neighbourhoods. Each criterion is the area's London percentile on its layer,
 * fit 1 at the better end falling to 0 at the other, weighted by its place in the order (the API's rank-order
 * weights). The list keeps one neighbourhood per borough: without that rule the cheap list is all Croydon.
 *
 * Families are ranked on schools, crime and nature only: nothing about who lives in an area is used.
 */
import type { GeographyId, MatchPack, PreferenceProfileV2 } from "./contracts";

export interface MatchRankingCriterion {
  /** The range layer the API scores (a map layer or a My match factor). */
  layer: string;
  better: "higher" | "lower";
  /** "Good primary schools within 1.5 km": the criteria list. */
  label: string;
  /** "Good primaries": the table's column. */
  column: string;
  icon: string;
  /** The raw value as the column shows it. */
  value: (raw: number) => string;
  /** "more than 90%", "less crime than 98%": the share of London's neighbourhoods it beats. */
  standing: (share: number) => string;
  /** Where the figure comes from, in words. */
  source: string;
}

export interface MatchRanking {
  slug: string;
  title: string;
  description: string;
  /** "schools, crime and nature": the subtitle's words. */
  rankedOn: string;
  criteria: readonly MatchRankingCriterion[];
  /** The method's own caveat, after the order-sets-weight line. */
  note: string;
  /** What is left out, and that My match can add it. */
  leftOut: string;
}

const ONE_DECIMAL = new Intl.NumberFormat("en-GB", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const WHOLE = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });
const pounds = (n: number) => `£${WHOLE.format(Math.round(n / 10) * 10)}`;

export const MATCH_RANKINGS: readonly MatchRanking[] = [
  {
    slug: "best-areas-for-families",
    title: "Best areas in London for families",
    description: "London neighbourhoods ranked for families on good primary schools nearby, low recorded crime and nature, one per borough, with the method and sources shown.",
    rankedOn: "schools, crime and nature",
    criteria: [
      {
        layer: "good-schools-nearby", better: "higher", label: "Good primary schools within 1.5 km", column: "Good primaries", icon: "school",
        value: (n) => WHOLE.format(n), standing: (share) => `more than ${share}%`,
        source: "Good primaries: state primaries within 1.5 km in England's top 25% for KS2 results, latest year (DfE performance tables).",
      },
      {
        layer: "crime", better: "lower", label: "Low recorded crime", column: "Crime per 1,000", icon: "crime",
        value: (n) => ONE_DECIMAL.format(n), standing: (share) => `less crime than ${share}%`,
        source: "Crime: police.uk, recorded crime per 1,000 residents over the latest 12 months.",
      },
      {
        layer: "nature-score", better: "higher", label: "Nature: green land, trees, reserves", column: "Nature", icon: "tree",
        value: (n) => `${WHOLE.format(n)} / 100`, standing: (share) => `greener than ${share}%`,
        source: "Nature: satellite green land, street trees per hectare and the distance to a nature reserve or SSSI (Natural England), as one London score.",
      },
    ],
    note: "Nothing about who lives in an area is used.",
    leftOut: "Price, commute and space are left out: add them in My match.",
  },
  {
    slug: "cheap-areas-with-good-transport",
    title: "Cheap areas in London with good transport",
    description: "London neighbourhoods ranked on a low price per m² and a short walk to a station, one per borough, with the method and sources shown. Area figures, never a home's value.",
    rankedOn: "price and station walk",
    criteria: [
      {
        layer: "price-per-square-metre", better: "lower", label: "Low price per m²", column: "Price per m²", icon: "home",
        value: (n) => `${pounds(n)}/m²`, standing: (share) => `cheaper than ${share}%`,
        source: "Price: HM Land Registry Price Paid with EPC floor areas, the area's median £ per m² over the latest 12 months; an area figure, never a home's value.",
      },
      {
        layer: "station-access", better: "lower", label: "Short walk to a station", column: "Station walk", icon: "train",
        value: (n) => `${ONE_DECIMAL.format(n)} min walk`, standing: (share) => `shorter than ${share}%`,
        source: "Stations: the walk to the nearest rail, Tube, Overground, DLR or tram station (OpenStreetMap).",
      },
    ],
    note: "Transport here is the walk to the nearest station, not how often trains run.",
    leftOut: "Schools, crime and green space are left out: add them in My match.",
  },
];

export function matchRankingBySlug(slug: string): MatchRanking | null {
  return MATCH_RANKINGS.find((ranking) => ranking.slug === slug) ?? null;
}

export function matchRankingPath(ranking: MatchRanking): string {
  return `/rankings/${ranking.slug}`;
}

/** How many rows the page lists (a borough each), and how many lead before "Show the next". */
export const MATCH_RANKING_ROWS = 25;
export const MATCH_RANKING_TOP = 5;

/**
 * The search as My match holds it: each criterion a percentile range, fit 1 at the better end (0 or 100) and
 * falling linearly to 0 at the other, so the fit is the area's standing. Budget is not a criterion: the
 * budget fields only satisfy the profile's schema (My match asks for the household's own).
 */
export function matchRankingProfile(ranking: MatchRanking): PreferenceProfileV2 {
  return {
    schemaVersion: "preference-profile.v2", market: "buy", targetBudget: 500_000, maximumBudget: 650_000,
    criteria: ranking.criteria.map((criterion) => criterion.better === "higher"
      ? { kind: "range", layer: criterion.layer, scale: "percentile", min: 100, max: null, softMin: 0, softMax: null }
      : { kind: "range", layer: criterion.layer, scale: "percentile", min: null, max: 0, softMin: null, softMax: 100 }),
  };
}

/** The part of a match result a ranking reads (the API's pack is 6–8 MB; this is what is kept). */
export interface RankedArea {
  geographyId: GeographyId;
  name: string;
  score: number;
  rankScore: number;
  components: { factorId: string; rawValue: number; percentile: number | null }[];
}

export interface MatchRankingPack {
  /** Each criterion's weight as the API scored it (0–1), in the ranking's order; null when the echo lacks it. */
  weights: (number | null)[];
  scored: number;
  areas: RankedArea[];
}

/** The API's pack cut to what the page reads: scored areas only, each criterion's value and London percentile. */
export function slimMatchPack(ranking: MatchRanking, pack: MatchPack): MatchRankingPack {
  const echo = (pack.criteria ?? []) as { id: string; weight?: number | null }[];
  const weights = ranking.criteria.map((criterion) => echo.find((item) => item.id === `range:${criterion.layer}`)?.weight ?? null);
  const areas = pack.values.flatMap((value): RankedArea[] => {
    if (value.excluded || value.score === null) return [];
    return [{
      geographyId: value.geographyId, name: value.displayName || value.title || value.name || value.geographyId,
      score: value.score, rankScore: value.rankScore ?? value.score,
      components: (value.components ?? []).map((component) => ({
        factorId: component.factorId, rawValue: component.rawValue, percentile: component.percentile ?? null,
      })),
    }];
  });
  return { weights, scored: areas.length, areas };
}

export interface MatchRankingCell { value: string; standing: string | null }

export interface MatchRankingRow {
  rank: number;
  geographyId: GeographyId;
  name: string;
  borough: string;
  fit: number;
  cells: (MatchRankingCell | null)[];
}

/** The share of London's neighbourhoods an area beats on a criterion, from its London percentile (0 lowest). */
export function beatenShare(criterion: MatchRankingCriterion, percentile: number): number {
  return Math.max(0, Math.min(100, Math.round(criterion.better === "higher" ? percentile : 100 - percentile)));
}

/**
 * The list: best first (score, then the unrounded score, then id, so a tie always reads the same way), at
 * most one neighbourhood per borough (the borough's best), `limit` rows. An area whose borough is unknown is
 * left out rather than let it take a borough's place.
 */
export function onePerBorough(ranking: MatchRanking, pack: MatchRankingPack,
  boroughOf: (id: GeographyId) => { id: string; name: string } | null, limit = MATCH_RANKING_ROWS): MatchRankingRow[] {
  const ordered = [...pack.areas].sort((a, b) => b.rankScore - a.rankScore || (a.geographyId < b.geographyId ? -1 : a.geographyId > b.geographyId ? 1 : 0));
  const taken = new Set<string>();
  const rows: MatchRankingRow[] = [];
  for (const area of ordered) {
    if (rows.length >= limit) break;
    const borough = boroughOf(area.geographyId);
    if (!borough || taken.has(borough.id)) continue;
    taken.add(borough.id);
    rows.push({
      rank: rows.length + 1, geographyId: area.geographyId, name: area.name, borough: borough.name, fit: area.score,
      cells: ranking.criteria.map((criterion) => {
        const component = area.components.find((item) => item.factorId === `range:${criterion.layer}`);
        if (!component) return null;
        return {
          value: criterion.value(component.rawValue),
          standing: component.percentile === null ? null : criterion.standing(beatenShare(criterion, component.percentile)),
        };
      }),
    });
  }
  return rows;
}

/** "61%": a weight as the criteria list shows it. */
export function weightPercent(weight: number | null): string {
  return weight === null ? "—" : `${Math.round(weight * 100)}%`;
}
