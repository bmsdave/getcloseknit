import type { GeographyId } from "./contracts";

/**
 * Building age (migration 139, api/area_api/build_age.py): when most of an area's homes were built, by era.
 * The map layer is categorical: its value is the era (1 = before 1900 ... 6 = 2000 onwards), painted in these
 * colours in Day and Night alike, never on a rank scale or in the viewer's palette.
 */
export const BUILD_AGE_LAYER = "build-age";

export interface BuildEra {
  id: "victorian" | "edwardian" | "interwar" | "postwar" | "late-20th" | "modern";
  label: string;
  years: string;
  /** The legend's tick: the era's first year. */
  tick: string;
  /**
   * One ramp for both themes: each colour reads 3:1 or more on the Day and the Night panel, no green hue
   * (web/tests/build-age.test.ts); the migration's legend repeats them.
   */
  colour: string;
}

export const BUILD_ERAS: readonly BuildEra[] = [
  { id: "victorian", label: "Georgian & Victorian", years: "before 1900", tick: "<1900", colour: "#c2453a" },
  { id: "edwardian", label: "Edwardian", years: "1900–1918", tick: "1900", colour: "#e06a10" },
  { id: "interwar", label: "Interwar", years: "1919–1939", tick: "1919", colour: "#d23d8a" },
  { id: "postwar", label: "Postwar", years: "1945–1972", tick: "1945", colour: "#8e5ae0" },
  { id: "late-20th", label: "Late 20th century", years: "1973–1999", tick: "1973", colour: "#1f78b6" },
  { id: "modern", label: "Modern", years: "2000 onwards", tick: "2000+", colour: "#1696a8" },
];

/** Layers whose values are classes, not amounts: their own colours, no rank, no palette, no reader's scale. */
export function isCategoricalLayer(layer: string): boolean {
  return layer === BUILD_AGE_LAYER;
}

/** The era a map value names (1-6), or null. */
export function eraOfValue(value: number | null | undefined): BuildEra | null {
  if (value === null || value === undefined || !Number.isFinite(value)) return null;
  return BUILD_ERAS[Math.round(value) - 1] ?? null;
}

/** Mirrors api/area_api/build_age.py (area-build-age.v1). */
export interface BuildAge {
  geographyId: GeographyId;
  period: string;
  homes: number;
  datedHomes: number;
  unknownHomes: number;
  eras: { id: BuildEra["id"]; label: string; years: string; homes: number; share: number | null }[];
  /** null under 50 homes of known period. */
  dominant: { id: BuildEra["id"]; label: string; years: string; era: number; share: number; mostly: boolean } | null;
  /** The card's words, "Mostly Georgian & Victorian (before 1900) · 62%"; null with dominant. */
  line: string | null;
  sourceVersions: string[];
}

export interface AreaBuildAgeResponse {
  schemaVersion: "area-build-age.v1";
  productReleaseId: string;
  dataMode: "release" | "demo";
  value: BuildAge | null;
  confidence: "high" | "medium" | "low" | "none";
  evidence: Record<string, unknown>[];
  sources: { release: string; sourceUrl: string; licence: string; attribution: string }[];
  caveats: string[];
}

export function buildAgePath(geographyId: GeographyId): string {
  return `/api/v1/areas/${encodeURIComponent(geographyId)}/build-age`;
}

/** The payload when it is an area-build-age.v1 envelope, else null. */
export function readBuildAge(payload: unknown): AreaBuildAgeResponse | null {
  const body = payload as AreaBuildAgeResponse | null;
  return body?.schemaVersion === "area-build-age.v1" && Array.isArray(body.caveats) ? body : null;
}

/** Demo mode has no build periods: an honest empty envelope shaped like the real thing. */
export function demoBuildAge(): AreaBuildAgeResponse {
  return {
    schemaVersion: "area-build-age.v1", productReleaseId: "preview-release", dataMode: "demo", value: null,
    confidence: "none", evidence: [], sources: [], caveats: ["Building age is loaded in real mode only."],
  };
}
