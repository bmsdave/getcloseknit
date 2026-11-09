import type { components } from "./api-types.gen";
import { parseSchoolFilter, schoolFilterText } from "./school-filter";

/**
 * Build your own top (issue #197): the request /schools/rank sends to POST /api/v1/schools/rank (school_rank.py,
 * the same scorer as the MCP rank_schools tool), and its share link, `#rankschools=v1.` + base64url(JSON) (the
 * profile links' packing). Opening a link re-runs the ranking on the current release. Lenient: unreadable parts are
 * dropped, never a blank page.
 */
type Schemas = components["schemas"];
export type SchoolRankMeasure = Schemas["SchoolMeasure"];
export type SchoolRankRow = Schemas["SchoolRankRow"];

export const RANK_SHARE_PREFIX = "#rankschools=v1.";
export const MAX_CRITERIA = 8;
export const WEIGHTS = [1, 2, 3, 4, 5] as const;
/** "Near a place": the radius chips, km (the API takes 0.2 to 5). */
export const RADIUS_CHOICES = [1, 1.5, 3] as const;
/** The list grows 50 at a time ("Show 50 more") up to the API's 200. */
export const RANK_PAGE = 50;
export const MAX_RANK_LIMIT = 200;

export type RankPool = "near" | "council" | "region" | "england";
export type RankDirection = "higher" | "lower";

export interface RankCriterion {
  measure: string;
  weight: number;
  direction: RankDirection;
  must_min?: number | null;
  must_max?: number | null;
}

/** The API's body (snake_case, as the MCP tool's arguments). */
export interface RankRequest {
  criteria: RankCriterion[];
  pool: RankPool;
  council?: string | null;
  region?: string | null;
  lat?: number | null;
  lng?: number | null;
  radius_km?: number | null;
  filter: string;
}

export interface RankCriterionEcho {
  measure: string;
  label: string;
  unit: string;
  weight: number;
  direction: RankDirection;
  withheld: boolean;
  mustMin?: number | null;
  mustMax?: number | null;
}

export interface RankResponse {
  schemaVersion: "school-rank.v1";
  productReleaseId: string;
  pool: { kind: RankPool; label: string; stateSchools: number; independentSchools: number };
  criteria: RankCriterionEcho[];
  rankedCount: number;
  schools: SchoolRankRow[];
  unscoredCount: number;
  excludedCount: number;
  independent: { urn: string; name: string }[];
  withheld: string[];
  withheldCriteria: string[];
  warnings: string[];
  caveats: string[];
}

export const LONDON_REGION = "E12000007";

/** A first ranking for secondaries: results first, then progress and attendance. */
export const DEFAULT_RANK_REQUEST: RankRequest = {
  criteria: [
    { measure: "ks4-attainment8", weight: 5, direction: "higher" },
    { measure: "ks4-progress8", weight: 3, direction: "higher" },
    { measure: "absence-overall-percent", weight: 2, direction: "lower" },
  ],
  pool: "region",
  region: LONDON_REGION,
  filter: "t.s",
};

/** The measures a picker offers: rankable ones only (pupil-mix measures stay out while their flag is off). */
export function pickableMeasures(
  measures: readonly SchoolRankMeasure[], chosen: readonly RankCriterion[], phase: RankPhase | null = null,
): SchoolRankMeasure[] {
  const taken = new Set(chosen.map((criterion) => criterion.measure));
  return measures.filter((measure) => measure.rankable && !taken.has(measure.id) && fitsPhase(measure.id, phase));
}

/** A first ranking for primaries: reading, writing and maths first, then reading progress and attendance. */
export const DEFAULT_PRIMARY_CRITERIA: RankCriterion[] = [
  { measure: "ks2-rwm-expected", weight: 5, direction: "higher" },
  { measure: "ks2-reading-progress", weight: 3, direction: "higher" },
  { measure: "absence-overall-percent", weight: 2, direction: "lower" },
];

export type RankPhase = "primary" | "secondary";

/** The phase a measure is published for: Key stage 2 primary, Key stages 4 and 5 secondary (their trends too); null: any. */
export function measurePhase(id: string): RankPhase | null {
  const base = id.replace(/^trend-/, "");
  if (base.startsWith("ks2-")) return "primary";
  if (base.startsWith("ks4-") || base.startsWith("ks5-")) return "secondary";
  return null;
}

function fitsPhase(id: string, phase: RankPhase | null): boolean {
  const own = measurePhase(id);
  return phase === null || own === null || own === phase;
}

/** The one phase a Schools filter keeps (Primary or Secondary alone), else null (several, or all). */
export function filterPhase(phases: readonly string[]): RankPhase | null {
  return phases.length === 1 && (phases[0] === "primary" || phases[0] === "secondary") ? phases[0] : null;
}

/**
 * The criteria once the phase changes: kept while they all fit it, else that phase's first ranking
 * (Attainment 8 and Progress 8 rank no primary: "0 ranked of 58").
 */
export function criteriaForPhase(criteria: readonly RankCriterion[], phase: RankPhase | null): RankCriterion[] {
  if (criteria.every((criterion) => fitsPhase(criterion.measure, phase))) return [...criteria];
  return [...(phase === "primary" ? DEFAULT_PRIMARY_CRITERIA : DEFAULT_RANK_REQUEST.criteria)];
}

/** The criterion a newly picked measure starts as: weight 3, the measure's own direction. */
export function newCriterion(measure: SchoolRankMeasure): RankCriterion {
  return { measure: measure.id, weight: 3, direction: measure.defaultDirection };
}

/** The picker's groups, in this order: the catalogue's kind, observations split into results, attendance and pupils. */
const MEASURE_GROUPS = [
  "Results", "Trends", "Attendance", "Ofsted", "Parent View", "Admissions", "Staff", "Money", "Capacity", "Pupils",
] as const;
type MeasureGroup = (typeof MEASURE_GROUPS)[number];
const KIND_GROUPS: Record<string, MeasureGroup> = {
  trend: "Trends", ofsted: "Ofsted", "parent-view": "Parent View", admissions: "Admissions", workforce: "Staff",
  finance: "Money", capacity: "Capacity",
};

export function measureGroup(measure: Pick<SchoolRankMeasure, "id" | "kind">): MeasureGroup {
  if (KIND_GROUPS[measure.kind]) return KIND_GROUPS[measure.kind];
  if (/^ks[245]-/.test(measure.id)) return "Results";
  if (measure.id.startsWith("absence-")) return "Attendance";
  if (measure.id === "pupils") return "Capacity";
  return "Pupils";
}

/** The picker's measures by group (optgroups), empty groups left out, the catalogue's order kept inside each. */
export function groupMeasures(measures: readonly SchoolRankMeasure[]): { label: MeasureGroup; measures: SchoolRankMeasure[] }[] {
  return MEASURE_GROUPS
    .map((label) => ({ label, measures: measures.filter((measure) => measureGroup(measure) === label) }))
    .filter((group) => group.measures.length > 0);
}

/** The chosen measure's description, without the label it opens with: "The latest published year." */
export function measureAbout(measure: Pick<SchoolRankMeasure, "label" | "description">): string {
  const text = measure.description.trim();
  if (!text.startsWith(`${measure.label}, `)) return text;
  const rest = text.slice(measure.label.length + 2);
  return rest.charAt(0).toUpperCase() + rest.slice(1);
}

/** "Must be at least 60", "Must be at most 6%", "Must be 40 to 60"; null without a must range. */
export function mustText(criterion: Pick<RankCriterion, "must_min" | "must_max" | "measure">, unit: string): string | null {
  const { must_min: min, must_max: max } = criterion;
  const text = (value: number) => formatRankValue(value, unit, criterion.measure);
  if (min != null && max != null) return `Must be ${text(min)} to ${text(max)}`;
  if (min != null) return `Must be at least ${text(min)}`;
  if (max != null) return `Must be at most ${text(max)}`;
  return null;
}

/** "98th": a part's percentile in the pool. */
export function percentileText(percentile: number): string {
  const whole = Math.round(percentile);
  const tens = whole % 100;
  const suffix = tens >= 11 && tens <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[whole % 10] ?? "th";
  return `${whole}${suffix}`;
}

/** "7 of 10 weight" on a row ranked without every figure; null when it has them all. */
export function coverageText(
  row: Pick<SchoolRankRow, "parts" | "missing">, criteria: readonly Pick<RankCriterionEcho, "weight" | "withheld">[],
): string | null {
  if (row.missing.length === 0) return null;
  const total = criteria.filter((criterion) => !criterion.withheld).reduce((sum, criterion) => sum + criterion.weight, 0);
  const has = row.parts.reduce((sum, part) => sum + part.weight, 0);
  return total > 0 && has < total ? `${has} of ${total} weight` : null;
}

/** A part's value as text, in the measure's unit: "62%", "£6,120", "+1.4 a year", "+0.98", "Good". */
export function formatRankValue(value: number, unit: string, measure: string): string {
  if (measure === "ofsted-legacy-overall") return ["", "Inadequate", "Requires improvement", "Good", "Outstanding"][value] ?? `${value}`;
  if (measure === "ofsted-report-card-lowest") {
    return ["", "Urgent improvement", "Needs attention", "Expected standard", "Strong standard", "Exceptional"][value] ?? `${value}`;
  }
  const number = (digits: number) => value.toLocaleString("en-GB", { maximumFractionDigits: digits });
  if (measure.startsWith("trend-")) return `${value > 0 ? "+" : ""}${number(1)} a year`;
  // Progress and value added sit either side of 0: always signed.
  if (unit === "progress") return `${value > 0 ? "+" : ""}${value.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  if (unit === "percent") return `${number(1)}%`;
  if (unit === "gbp") return `£${value.toLocaleString("en-GB", { maximumFractionDigits: 0 })}`;
  return number(2);
}

/** A point to 3 decimals (about 100 m): what a share link carries, never the exact place. */
export function roundPoint(value: number | null | undefined): number | null {
  return value == null ? null : Math.round(value * 1000) / 1000;
}

/** `#rankschools=v1.` + the request, a near pool's point rounded to about 100 m. */
export function encodeRankShare(request: RankRequest): string {
  const shared = { ...request, lat: roundPoint(request.lat), lng: roundPoint(request.lng) };
  const bytes = new TextEncoder().encode(JSON.stringify(shared));
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return `${RANK_SHARE_PREFIX}${btoa(binary).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "")}`;
}

/** none: no #rankschools= in the address; ok: read; failed: nothing usable. */
export type RankShareRead = { status: "none" | "failed"; request: null } | { status: "ok"; request: RankRequest };

export function decodeRankShare(fragment: string): RankShareRead {
  if (!fragment.startsWith(RANK_SHARE_PREFIX)) return { status: "none", request: null };
  try {
    const body = fragment.slice(RANK_SHARE_PREFIX.length).split("&")[0];
    const standard = body.replaceAll("-", "+").replaceAll("_", "/");
    const bytes = Uint8Array.from(atob(standard.padEnd(Math.ceil(standard.length / 4) * 4, "=")), (c) => c.charCodeAt(0));
    const request = normaliseRankRequest(JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes)) as unknown);
    return request ? { status: "ok", request } : { status: "failed", request: null };
  } catch {
    return { status: "failed", request: null };
  }
}

const POOLS = new Set<RankPool>(["near", "council", "region", "england"]);

/** Keeps what can be read (a measure id, a 1-5 weight, a direction, number bounds); drops the rest. */
export function normaliseRankRequest(value: unknown): RankRequest | null {
  if (typeof value !== "object" || value === null) return null;
  const raw = value as Record<string, unknown>;
  const num = (source: Record<string, unknown>, key: string) => (typeof source[key] === "number" && Number.isFinite(source[key]) ? source[key] as number : null);
  const criteria: RankCriterion[] = [];
  for (const item of Array.isArray(raw.criteria) ? raw.criteria : []) {
    if (typeof item !== "object" || item === null) continue;
    const entry = item as Record<string, unknown>;
    if (typeof entry.measure !== "string" || !entry.measure || criteria.some((c) => c.measure === entry.measure)) continue;
    const weight = num(entry, "weight");
    criteria.push({
      measure: entry.measure,
      weight: weight !== null && weight >= 1 && weight <= 5 ? Math.round(weight) : 3,
      direction: entry.direction === "lower" ? "lower" : "higher",
      must_min: num(entry, "must_min"), must_max: num(entry, "must_max"),
    });
  }
  if (criteria.length === 0) return null;
  const text = (key: string) => (typeof raw[key] === "string" && raw[key] ? raw[key] as string : null);
  const pool = POOLS.has(raw.pool as RankPool) ? raw.pool as RankPool : "region";
  return {
    criteria: criteria.slice(0, MAX_CRITERIA),
    pool,
    council: text("council"), region: text("region") ?? LONDON_REGION,
    lat: num(raw, "lat"), lng: num(raw, "lng"), radius_km: num(raw, "radius_km"),
    filter: text("filter") ?? "on",
  };
}

/**
 * A Schools filter without its free-school-meals threshold: a pasted ?schools= must not narrow a ranking by who a
 * school serves while pupil-mix measures stay descriptive (CLOSE_KNIT_SCHOOL_PUPIL_MIX_RANKED off).
 */
export function withoutPupilMixFilter(text: string): string {
  const filter = parseSchoolFilter(text);
  if (!filter || filter.measure?.id !== "fsm6Share") return text;
  return schoolFilterText({ ...filter, measure: null });
}

export interface RankBodyOptions {
  /** Ranked schools to return; left out at the API's 50. */
  limit?: number;
  /** false while the pupil-mix flag is off: the FSM filter is dropped. */
  pupilMixRanked?: boolean;
}

/** The body POSTed: nulls left out, so the API's defaults apply. */
export function rankRequestBody(request: RankRequest, { limit, pupilMixRanked = true }: RankBodyOptions = {}): string {
  const criteria = request.criteria.map(({ must_min, must_max, ...rest }) => ({
    ...rest, ...(must_min != null ? { must_min } : {}), ...(must_max != null ? { must_max } : {}),
  }));
  const optional = Object.fromEntries(
    (["council", "region", "lat", "lng", "radius_km"] as const).filter((key) => request[key] != null).map((key) => [key, request[key]]),
  );
  const filter = pupilMixRanked ? request.filter : withoutPupilMixFilter(request.filter);
  const more = limit && limit !== RANK_PAGE ? { limit: Math.min(limit, MAX_RANK_LIMIT) } : {};
  return JSON.stringify({ criteria, pool: request.pool, filter, ...optional, ...more });
}
