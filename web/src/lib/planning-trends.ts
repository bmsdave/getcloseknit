import type { GeographyId } from "./contracts";

/**
 * Home works and refusals (migration 140, api/area_api/planning_trends.py): householder planning decisions per area
 * and year. Two map layers in Homes & area: home works a year per 1,000 homes (neutral) and the share refused
 * (good-low, lib/palettes.ts). London neighbourhoods from the GLA datahub, every other area its council's PS2 count.
 */
export const HOME_WORKS_LAYER = "planning-home-works";
export const REFUSAL_LAYER = "planning-refusal-rate";
/** Renovation (migration 143): 0-100, higher is easier; conservation areas and Article 4 drawn over it. */
export const RENOVATION_LAYER = "planning-renovation";

export interface PlanningFigure {
  /** A year per 1,000 homes, or % refused. */
  value: number;
  decided: number;
  /** The area the figure is from: the area itself, its MSOA or its council. */
  carrierId: GeographyId;
  quality: "observed" | "fallback";
  compare: { label: string | null; value: number | null };
  /** The card's words, "9.4 a year per 1,000 homes · London 7.0". */
  line: string;
}

/** Approval by kind of works (London, from the datahub's descriptions). */
export interface PlanningKind {
  kind: "loft" | "rear" | "side" | "basement" | "outbuilding" | "front" | "windows";
  label: string;
  /** % granted. */
  approval: number;
  decided: number;
  granted: number;
  carrierId: GeographyId;
  quality: "observed" | "fallback";
  /** The MSOA or borough the figure is from when it is not the area's own. */
  where?: string | null;
  /** London's approval for the kind. */
  compare: { label: string; value: number | null };
  /** "78% approved · 112 decided", "… in Islington 012" for a fallback. */
  line: string;
}

/** Renovation: 60% approval, 30% land outside conservation areas and Article 4, 10% few listed buildings. */
export interface PlanningRenovation {
  value: number;
  regionPercentile: number | null;
  approval: number;
  /** 0..1 of the area's land. */
  restrictedShare: number;
  conservationShare: number;
  article4Share: number;
  listed: number;
  homes: number;
  decided: number;
  quality: "observed" | "fallback";
  carrierId: GeographyId;
  /** "61/100 · 79% approved · 58% conservation or Article 4 · 31 listed". */
  line: string;
}

export interface PlanningYear {
  year: number;
  /** null where the borough's datahub feed is under 70% of its PS2 count. */
  decided: number | null;
  refused: number | null;
  quarters: number;
}

/** Mirrors api/area_api/planning_trends.py (area-planning-trends.v1). */
export interface PlanningTrends {
  geographyId: GeographyId;
  window: { first: number; last: number };
  source: "datahub" | "ps2";
  homeWorks: PlanningFigure | null;
  refusals: PlanningFigure | null;
  /** null outside the datahub (outside London, or a borough whose feed is short). */
  kinds?: PlanningKind[] | null;
  renovation?: PlanningRenovation | null;
  years: PlanningYear[];
  sourceVersions: string[];
}

export interface AreaPlanningTrendsResponse {
  schemaVersion: "area-planning-trends.v1";
  productReleaseId: string;
  dataMode: "release" | "demo";
  value: PlanningTrends | null;
  confidence: "high" | "medium" | "low" | "none";
  evidence: Record<string, unknown>[];
  sources: { release: string; sourceUrl: string; licence: string; attribution: string }[];
  caveats: string[];
}

export function planningTrendsPath(geographyId: GeographyId): string {
  return `/api/v1/areas/${encodeURIComponent(geographyId)}/planning-trends`;
}

/** The payload when it is an area-planning-trends.v1 envelope, else null. */
export function readPlanningTrends(payload: unknown): AreaPlanningTrendsResponse | null {
  const body = payload as AreaPlanningTrendsResponse | null;
  return body?.schemaVersion === "area-planning-trends.v1" && Array.isArray(body.caveats) ? body : null;
}

/** Demo mode has no decisions: an honest empty envelope shaped like the real thing. */
export function demoPlanningTrends(): AreaPlanningTrendsResponse {
  return {
    schemaVersion: "area-planning-trends.v1", productReleaseId: "preview-release", dataMode: "demo", value: null,
    confidence: "none", evidence: [], sources: [], caveats: ["Home works and refusals are loaded in real mode only."],
  };
}

/** The bars' caption: whose counts they are. */
export function barsCaption(trends: PlanningTrends): string {
  return trends.source === "datahub" ? "Householder applications decided here, by year"
    : "Householder decisions in the council, by year";
}

/** Bar heights 0..1 against the tallest year; a missing year is null. */
export function barShares(years: readonly PlanningYear[]): (number | null)[] {
  const top = Math.max(0, ...years.map((year) => year.decided ?? 0));
  return years.map((year) => (year.decided === null ? null : top > 0 ? year.decided / top : 0));
}
