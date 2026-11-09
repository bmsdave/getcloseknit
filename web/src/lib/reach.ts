/**
 * The reach map's sums (docs/reach-map.md §5): a pin's row of minutes, by origin in meta.order, decoded, combined with a
 * second pin's and held against the slider's limit. Every number is minutes from an area TO the pin. No map, no DOM and
 * no request here: the slider's whole path is these functions, which is why a move costs nothing.
 */
import type { GeographyId } from "./contracts";

export const REACH_BANDS = ["weekday-am", "weekday-day", "weekday-pm", "late-evening", "saturday"] as const;
export type ReachBandId = (typeof REACH_BANDS)[number];

export const REACH_MODES = ["transit", "walk", "cycle", "car"] as const;
export type ReachModeId = (typeof REACH_MODES)[number];
export const DEFAULT_REACH_MODE: ReachModeId = "transit";

export const REACH_UNREACHABLE = 255;
export const DEFAULT_REACH_BAND: ReachBandId = "weekday-am";
export const DEFAULT_REACH_MINUTES = 45;
export const REACH_MIN_MINUTES = 5;
export const REACH_MAX_MINUTES = 120;
export const REACH_MINUTES_STEP = 5;
export const MAX_REACH_PINS = 3;
/** The fairest view keeps the areas whose longest trip is this close to the best one (reach.FAIREST_MARGIN_MINUTES). */
export const REACH_FAIREST_MARGIN = 10;

export type ReachView = "all" | "fairest";
export const REACH_VIEWS: readonly ReachView[] = ["all", "fairest"];

/** How one pin is reached: each pin has its own way, band and limit. */
export interface ReachPinSettings {
  mode: ReachModeId;
  band: ReachBandId;
  minutes: number;
}

export interface ReachPin extends Partial<ReachPinSettings> {
  lsoaId: GeographyId;
  /** [lng, lat] of the tap. Memory only: never in a request, the address, storage, a log or analytics. Null after a reload. */
  at: [number, number] | null;
}

export interface ReachState {
  pins: (ReachPin & ReachPinSettings)[];
  view: ReachView;
}

export interface ReachBand {
  id: ReachBandId;
  label: string;
  departure: string;
  confidence: "normal" | "low";
  status: "ready" | "withheld" | "not-loaded";
  version: string | null;
  caveat: string | null;
}

/** GET /api/v1/reach/meta. With the flag off every key stays and the values are null. */
export interface ReachMode {
  id: ReachModeId;
  label: string;
  status: "ready" | "withheld" | "not-loaded";
  /** A street mode's version; transit's are on its bands. */
  version: string | null;
  caveat: string | null;
}

/** London's own matrix, or England's (every England LSOA: TTM 2023 outside our London run, docs/reach-map.md §14). */
export type ReachCoverage = "london" | "england";

export interface ReachMeta {
  schemaVersion: string;
  coverage?: ReachCoverage;
  available: boolean;
  reason: "not-loaded" | "withheld" | null;
  withheld: string[];
  networkReleaseId: string | null;
  orderHash: string | null;
  order: string[] | null;
  points: [number, number][] | null;
  nationalRailOnly: number[] | null;
  transitSource: "tfl" | "all" | null;
  modes: ReachMode[] | null;
  unreachable: number;
  capMinutes: number;
  rangeMarginMinutes: number;
  defaultBand: ReachBandId | null;
  bands: ReachBand[] | null;
  attribution: string | null;
  caveats: string[] | null;
  /** The exact-pin rule (reach.pin_blend), null while exact pins are withheld: then a pin reads its area's row. */
  pinBlend?: ReachPinBlend | null;
}

export interface ReachPinBlend {
  neighbours: number;
  power: number;
  floorKm: number;
  minShare: number;
  walkMetresPerMinute: number;
  detour: number;
  floorMetresPerMinute: Record<string, number>;
  /** Street ways (`paceModes`) scale each neighbour at least `paceMinKm` from the origin to the origin's line to the pin. */
  paceMinKm?: number;
  paceModes?: string[];
}

export type ReadyReachMeta = ReachMeta & {
  available: true; orderHash: string; order: string[]; points: [number, number][]; nationalRailOnly: number[];
  defaultBand: ReachBandId; bands: ReachBand[]; attribution: string;
};

/** GET /api/v1/reach/rows/{lsoa_id}. */
export interface ReachRowBody {
  available: boolean;
  /** Why a row is not available: "not-loaded" for a band not held there yet (one map, §15). */
  reason?: "not-loaded" | "withheld" | null;
  lsoaId: string;
  band: string;
  matrixVersion: string | null;
  orderHash: string | null;
  length: number | null;
  p10: string | null;
  p50: string | null;
  p90: string | null;
}

export interface ReachRow {
  lsoaId: string;
  band: string;
  version: string;
  orderHash: string;
  p10: Uint8Array;
  p50: Uint8Array;
  p90: Uint8Array;
}

/** The map can use this answer. Withheld and not-loaded alike draw nothing. */
export function isReadyMeta(meta: ReachMeta): meta is ReadyReachMeta {
  return meta.available && !!meta.order && !!meta.points && !!meta.nationalRailOnly && !!meta.bands && !!meta.orderHash
    && !!meta.defaultBand && !!meta.attribution;
}

export function decodeReachBytes(base64: string): Uint8Array {
  return Uint8Array.from(atob(base64), (character) => character.charCodeAt(0));
}

/** A row the map can use, or null: withheld, not loaded, or not the length it says. */
export function decodeReachRow(body: ReachRowBody): ReachRow | null {
  const { p10, p50, p90, length, matrixVersion, orderHash } = body;
  if (!body.available || !p10 || !p50 || !p90 || !matrixVersion || !orderHash) return null;
  const decoded = { p10: decodeReachBytes(p10), p50: decodeReachBytes(p50), p90: decodeReachBytes(p90) };
  if (Object.values(decoded).some((bytes) => bytes.length !== length)) return null;
  return { lsoaId: body.lsoaId, band: body.band, version: matrixVersion, orderHash, ...decoded };
}

/** Pins' p50 as one row: the slower of the two, so 255 wins. With no pin, all zeros: nothing is veiled. */
export function combineReach(rows: readonly Uint8Array[], length: number): Uint8Array {
  if (rows.length === 0) return new Uint8Array(length);
  if (rows.length === 1) return rows[0];
  return rows[0].map((value, index) => Math.max(value, rows[1][index]));
}

/** The indexes within `limit` minutes. 255 is never within: the limit stops at 120. */
export function reachWithin(combined: Uint8Array, limit: number): number[] {
  const within: number[] = [];
  combined.forEach((value, index) => { if (value <= limit) within.push(index); });
  return within;
}

/**
 * What a move changes: the indexes that come in and go out between limit `previous` and `next`. A pin or band change
 * passes the row the mask showed as `from` (null: nothing was shown).
 */
export function reachDelta(combined: Uint8Array, previous: number, next: number, from: Uint8Array | null = combined): { in: number[]; out: number[] } {
  const delta: { in: number[]; out: number[] } = { in: [], out: [] };
  combined.forEach((value, index) => {
    const was = from !== null && from[index] <= previous;
    const is = value <= next;
    if (is !== was) (is ? delta.in : delta.out).push(index);
  });
  return delta;
}

/** The model's range: p10 and p90 widened by the margin, the same rule as the MCP's. A 255 high end reads the cap. */
export function reachRange(p10: number, p90: number, margin: number, cap: number): [number, number] {
  return [Math.max(0, p10 - margin), p90 === REACH_UNREACHABLE ? cap : Math.min(cap, p90 + margin)];
}

type RangeRules = Pick<ReachMeta, "rangeMarginMinutes" | "capMinutes">;

/** One pin's words for the area at `index`. In a weak band a 255 means no trip was found, never out of reach. */
export function reachLine(row: ReachRow, index: number, weak: boolean, rules: RangeRules): string {
  const minutes = row.p50[index];
  if (minutes === REACH_UNREACHABLE) return weak ? "No trip found" : "Over 2 hours or no trip found";
  if (rules.rangeMarginMinutes === 0) return `${minutes} min`;
  const [low, high] = reachRange(row.p10[index], row.p90[index], rules.rangeMarginMinutes, rules.capMinutes);
  return `${minutes} min, range ${low}-${high}`;
}

/** The tooltip for an area: a line per pin, then National Rail's note. Empty outside the matrix or with no pin. */
export function reachHoverLines(id: string, rows: readonly ReachRow[], weak: boolean, meta: Pick<ReachMeta, "order" | "nationalRailOnly"> & RangeRules): string[] {
  const index = meta.order?.indexOf(id) ?? -1;
  if (index < 0 || rows.length === 0) return [];
  const lines = rows.map((row, pin) => `${rows.length > 1 ? `Pin ${pin + 1}: ` : ""}${reachLine(row, index, weak, meta)}`);
  return [...lines, ...(meta.nationalRailOnly?.includes(index) ? ["National Rail not modelled: may be quicker"] : []), "Between area centres, not door to door"];
}

/** A street mode has one time and no timetable: no spread, no National Rail note, whatever transit's meta says. */
export function reachRules<T extends ReachMeta>(meta: T, mode: ReachModeId): T {
  return mode === "transit" ? meta : { ...meta, rangeMarginMinutes: 0, nationalRailOnly: [] };
}

/** The credit line: National Rail's absence is named only while it is absent. */
export function reachCredit(meta: Pick<ReachMeta, "attribution" | "transitSource">): string {
  return meta.transitSource === "all" ? `${meta.attribution}` : `${meta.attribution} · National Rail not modelled`;
}

export function reachLegendLine(minutes: number, pins: number): string {
  if (pins === 0) return "Tap the map to drop a pin";
  return `Within ${minutes} min of ${pins === 1 ? "the pin" : "both pins"}`;
}

// ---- The address: reach=E01000001,E01004394&reachBand=weekday-am,saturday&reachMinutes=45,30&reachView=fairest. ----
// Codes only, never a coordinate. A list holds one value per pin; a single value is every pin's (older links).

const REACH_PARAMS = ["reach", "reachBand", "reachMinutes", "reachMode", "reachView"] as const;
const CODE = /^E\d{8}$/;
const PREFIX = "uk:lsoa:";

export interface ReachAddress {
  pins: GeographyId[];
  /** The first pin's, or the defaults: what a new pin starts with. */
  band: ReachBandId;
  minutes: number;
  mode: ReachModeId;
  /** One per pin, in order. */
  settings: ReachPinSettings[];
  view: ReachView;
  /** The taps, one per pin, when the panel moves to England's matrix: memory only, never in the address. */
  at?: ([number, number] | null)[];
}

const validBand = (value: string | undefined): ReachBandId => (value && REACH_BANDS.includes(value as ReachBandId) ? value as ReachBandId : DEFAULT_REACH_BAND);
const validMode = (value: string | undefined): ReachModeId => (value && REACH_MODES.includes(value as ReachModeId) ? value as ReachModeId : DEFAULT_REACH_MODE);
const validMinutes = (value: string | undefined): number => {
  const minutes = Number(value);
  return minutes >= REACH_MIN_MINUTES && minutes <= REACH_MAX_MINUTES && minutes % REACH_MINUTES_STEP === 0 ? minutes : DEFAULT_REACH_MINUTES;
};

/** What an address asks for; anything invalid is dropped silently, as other map parameters are. */
export function parseReachQuery(search: string): ReachAddress {
  const parameters = new URLSearchParams(search);
  const raw = (parameters.get("reach") ?? "").split(",");
  const list = (key: string) => (parameters.get(key) ?? "").split(",");
  const bands = list("reachBand");
  const minutes = list("reachMinutes");
  const modes = list("reachMode");
  // A value per pin as written, or the one value for all: a dropped code drops its own settings.
  const at = (values: string[], position: number) => (values.length === 1 ? values[0] : values[position]);
  const seen = new Set<string>();
  const kept: { code: string; settings: ReachPinSettings }[] = [];
  raw.forEach((code, position) => {
    if (!CODE.test(code) || seen.has(code) || kept.length >= MAX_REACH_PINS) return;
    seen.add(code);
    kept.push({ code, settings: { band: validBand(at(bands, position)), minutes: validMinutes(at(minutes, position)), mode: validMode(at(modes, position)) } });
  });
  const first = kept[0]?.settings ?? { band: validBand(bands[0]), minutes: validMinutes(minutes[0]), mode: validMode(modes[0]) };
  const view = parameters.get("reachView");
  return {
    ...first,
    pins: kept.map((entry) => `${PREFIX}${entry.code}` as GeographyId),
    settings: kept.map((entry) => entry.settings),
    view: view && REACH_VIEWS.includes(view as ReachView) ? view as ReachView : "all",
  };
}

/** One parameter: left out when every pin has the default, one value when all agree, else a value per pin. */
function settingParameter(values: readonly string[], fallback: string): string | null {
  if (values.every((value) => value === fallback)) return null;
  return values.every((value) => value === values[0]) ? values[0] : values.join(",");
}

/** The reach part of the address; defaults are left out. It takes each pin's id and settings: `at` has no way in. */
export function reachQuery(state: { pins: readonly ({ lsoaId: string } & Partial<ReachPinSettings>)[]; band: ReachBandId; minutes: number; mode?: ReachModeId; view?: ReachView }): string {
  if (state.pins.length === 0) return "";
  const parameters = new URLSearchParams({ reach: state.pins.map((pin) => pin.lsoaId.slice(PREFIX.length)).join(",") });
  const band = settingParameter(state.pins.map((pin) => pin.band ?? state.band), DEFAULT_REACH_BAND);
  const minutes = settingParameter(state.pins.map((pin) => String(pin.minutes ?? state.minutes)), String(DEFAULT_REACH_MINUTES));
  const mode = settingParameter(state.pins.map((pin) => pin.mode ?? state.mode ?? DEFAULT_REACH_MODE), DEFAULT_REACH_MODE);
  if (band) parameters.set("reachBand", band);
  if (minutes) parameters.set("reachMinutes", minutes);
  if (mode) parameters.set("reachMode", mode);
  if (state.view === "fairest" && state.pins.length > 1) parameters.set("reachView", "fairest");
  return parameters.toString();
}

/** The map's address with `reach` (a reachQuery string, "" for none) in place of any reach params it had. */
export function withReachQuery(query: string, reach: string): string {
  const parameters = new URLSearchParams(query);
  for (const key of REACH_PARAMS) parameters.delete(key);
  new URLSearchParams(reach).forEach((value, key) => parameters.set(key, value));
  return parameters.toString();
}

// ---- Exact pins (docs/reach-map.md §12): a tap's minutes from its nearest area centres, here in the browser. ----

/** Great-circle km, as personal_places.haversine_km (R 6371). */
function haversineKm(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const rad = Math.PI / 180;
  const a = Math.sin(((lat2 - lat1) * rad) / 2) ** 2 + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(((lon2 - lon1) * rad) / 2) ** 2;
  return 6371 * 2 * Math.asin(Math.sqrt(a));
}

/** A street walk between two [lng, lat] points, as reach.walk_minutes: the line times the detour. */
export function reachWalkMinutes(at: readonly [number, number], point: readonly [number, number], rule: Pick<ReachPinBlend, "detour" | "walkMetresPerMinute">): number {
  return haversineKm(at[1], at[0], point[1], point[0]) * 1000 * rule.detour / rule.walkMetresPerMinute;
}

/** The area points nearest a tap, by index in the order, weighted 1/max(km, floor)^power and summing to 1: reach.pin_weights. */
export function reachPinWeights(points: readonly ([number, number] | null)[], at: readonly [number, number], rule: ReachPinBlend): { index: number; weight: number }[] {
  const near = points.flatMap((point, index) => (point ? [{ km: haversineKm(at[1], at[0], point[1], point[0]), index }] : []))
    .sort((a, b) => a.km - b.km || a.index - b.index).slice(0, rule.neighbours);
  const raw = near.map(({ km, index }) => ({ index, weight: 1 / Math.max(km, rule.floorKm) ** rule.power }));
  const total = raw.reduce((sum, entry) => sum + entry.weight, 0);
  return raw.map(({ index, weight }) => ({ index, weight: weight / total }));
}

/**
 * A tap's row from its neighbours' rows: reach.blend_cells. A neighbour counts where its p50 has a trip; under
 * `minShare` of the weight with one, the cell is 255; p90 is 255 when a counted neighbour's is. `walks` is the line walk
 * from each origin to the tap, `hops[n]` from each origin to neighbour n: street ways (`paceModes`) scale each counted
 * neighbour at least `paceMinKm` from the origin by walk / hop (the mean stands with none) and take no walk cap; transit's
 * walk caps within the cap. The line at the way's top speed floors all.
 */
export function blendReachRows(rows: readonly ReachRow[], weights: readonly number[], walks: readonly (number | null)[] | null, rule: Pick<ReachPinBlend, "minShare" | "walkMetresPerMinute" | "detour" | "floorMetresPerMinute" | "paceMinKm" | "paceModes">, lsoaId: string, mode: string = "transit", hops: readonly (readonly (number | null)[])[] | null = null): ReachRow {
  const length = rows[0]?.p50.length ?? 0;
  const top = rule.floorMetresPerMinute[mode === "transit-all" ? "transit" : mode] ?? rule.floorMetresPerMinute.transit;
  const street = rule.paceMinKm !== undefined && (rule.paceModes ?? []).includes(mode);
  const near = ((rule.paceMinKm ?? 0) * 1000 * rule.detour) / rule.walkMetresPerMinute;
  const out = { p10: new Uint8Array(length), p50: new Uint8Array(length), p90: new Uint8Array(length) };
  for (let origin = 0; origin < length; origin += 1) {
    const walk = walks?.[origin];
    const sums = (paced: boolean) => {
      let share = 0;
      let fast = 0;
      let mid = 0;
      let slow = 0;
      rows.forEach((row, position) => {
        if (row.p50[origin] === REACH_UNREACHABLE) return;
        const hop = hops?.[position]?.[origin];
        if (paced && (walk === null || walk === undefined || hop === null || hop === undefined || hop < near)) return;
        const scale = paced ? walk! / hop! : 1;
        const weight = weights[position];
        share += weight;
        fast += weight * row.p10[origin] * scale;
        mid += weight * row.p50[origin] * scale;
        slow += weight * row.p90[origin] * scale;
      });
      return { share, fast, mid, slow };
    };
    const counted = sums(false);
    const slowGap = rows.some((row) => row.p50[origin] !== REACH_UNREACHABLE && row.p90[origin] === REACH_UNREACHABLE);
    const paced = street ? sums(true) : null;
    const used = paced && paced.share > 0 ? paced : counted;
    let cell = counted.share < rule.minShare
      ? [REACH_UNREACHABLE, REACH_UNREACHABLE, REACH_UNREACHABLE]
      : [Math.floor(used.fast / used.share + 0.5), Math.floor(used.mid / used.share + 0.5), slowGap ? REACH_UNREACHABLE : Math.floor(used.slow / used.share + 0.5)];
    if (walk !== null && walk !== undefined) {
      // reach.blend_cells: transit's walk caps within the cap; the line at the way's top speed floors, past the cap is 255.
      const cap = Math.floor(walk + 0.5);
      const floor = Math.floor((walk * rule.walkMetresPerMinute) / (rule.detour * top) + 0.5);
      if (cap <= REACH_MAX_MINUTES && !street) cell = cell.map((value) => Math.min(value, cap));
      cell = cell.map((value) => (value === REACH_UNREACHABLE || Math.max(value, floor) > REACH_MAX_MINUTES ? REACH_UNREACHABLE : Math.max(value, floor)));
    }
    [out.p10[origin], out.p50[origin], out.p90[origin]] = cell;
  }
  const first = rows[0];
  return { lsoaId, band: first?.band ?? "", version: first?.version ?? "", orderHash: first?.orderHash ?? "", ...out };
}

// ---- Several pins (docs/reach-map.md §12): the same rules as find_areas (reach.combine_pins, reach.fairest). ----

export interface ReachPinsArea {
  meetsAll: boolean;
  /** The slowest trip; null when a pin has none. */
  longest: number | null;
  longestPin: number;
  /** The pin with the fewest minutes to spare; a pin with no trip first, the earlier pin on a tie. */
  binding: number;
  spare: number | null;
  total: number | null;
}

export function combinePins(rows: readonly Uint8Array[], limits: readonly number[]): ReachPinsArea[] {
  const length = rows[0]?.length ?? 0;
  const out: ReachPinsArea[] = [];
  for (let index = 0; index < length; index += 1) {
    const trips = rows.map((row) => (row[index] === REACH_UNREACHABLE ? null : row[index]));
    const spare = trips.map((trip, pin) => (trip === null ? null : limits[pin] - trip));
    let binding = 0;
    spare.forEach((value, pin) => {
      const best = spare[binding];
      if (best === null) return;
      if (value === null || value < best) binding = pin;
    });
    const missing = trips.findIndex((trip) => trip === null);
    let longestPin = missing;
    if (missing < 0) {
      longestPin = 0;
      trips.forEach((trip, pin) => { if ((trip as number) > (trips[longestPin] as number)) longestPin = pin; });
    }
    out.push({
      meetsAll: missing < 0 && spare.every((value) => (value as number) >= 0),
      longest: missing < 0 ? trips[longestPin] : null,
      longestPin,
      binding,
      spare: spare[binding],
      total: missing < 0 ? (trips as number[]).reduce((sum, trip) => sum + trip, 0) : null,
    });
  }
  return out;
}

/** The areas that meet every limit with the longest trip within `margin` of the best one, best first. */
export function reachFairest(areas: readonly ReachPinsArea[], margin = REACH_FAIREST_MARGIN): number[] {
  const meeting = areas.flatMap((area, index) => (area.meetsAll ? [{ index, longest: area.longest as number, total: area.total as number }] : []))
    .sort((a, b) => a.longest - b.longest || a.total - b.total || a.index - b.index);
  if (meeting.length === 0) return [];
  return meeting.filter((entry) => entry.longest <= meeting[0].longest + margin).map((entry) => entry.index);
}

/** The mask's row: 0 where an area is shown, 255 where it is veiled, painted at limit 0. */
export function reachMask(areas: readonly ReachPinsArea[], view: ReachView): Uint8Array {
  const mask = new Uint8Array(areas.length).fill(REACH_UNREACHABLE);
  const shown = view === "fairest" ? reachFairest(areas) : areas.flatMap((area, index) => (area.meetsAll ? [index] : []));
  for (const index of shown) mask[index] = 0;
  return mask;
}

/** The legend's line for several pins, each with its own limit. */
export function reachPinsLegendLine(pins: readonly { minutes: number }[], view: ReachView, shown: number): string {
  if (pins.length === 0) return "Tap the map to drop a pin";
  if (pins.length === 1) return reachLegendLine(pins[0].minutes, 1);
  if (shown === 0) return "No area is within every pin's limit";
  if (view === "fairest") return `Fairest for all ${pins.length} pins: longest trip within ${REACH_FAIREST_MARGIN} min of the best`;
  const same = pins.every((pin) => pin.minutes === pins[0].minutes);
  if (!same) return "Within each pin's own limit";
  return pins.length === 2 ? reachLegendLine(pins[0].minutes, 2) : `Within ${pins[0].minutes} min of all ${pins.length} pins`;
}

/** The hover's last line for several pins: which trip is the tight one, or the longest in the fairest view. */
export function reachBindingLine(area: ReachPinsArea, view: ReachView): string {
  if (view === "fairest") return area.longest === null ? `Pin ${area.longestPin + 1}: no trip found` : `Longest trip: Pin ${area.longestPin + 1}, ${area.longest} min`;
  if (area.spare === null) return `Pin ${area.binding + 1} sets the limit: no trip found`;
  return area.spare >= 0
    ? `Pin ${area.binding + 1} sets the limit: ${area.spare} min to spare`
    : `Pin ${area.binding + 1} sets the limit: ${-area.spare} min over`;
}

export interface ReachHoverPin {
  row: ReachRow;
  /** The pin's band under-reports: a 255 reads "No trip found". */
  weak: boolean;
  rules: Pick<ReachMeta, "nationalRailOnly"> & RangeRules;
}

/**
 * The tooltip with several pins, each in its own way and band: a line per pin, the one that sets the limit (or the
 * longest trip in the fairest view), then National Rail's note. Empty outside the matrix or with no pin.
 */
export function reachPinsHoverLines(id: string, pins: readonly ReachHoverPin[], areas: readonly ReachPinsArea[] | null, view: ReachView, order: readonly string[] | null, exact: boolean): string[] {
  const index = order?.indexOf(id) ?? -1;
  if (index < 0 || pins.length === 0) return [];
  const lines = pins.map((pin, position) => `${pins.length > 1 ? `Pin ${position + 1}: ` : ""}${reachLine(pin.row, index, pin.weak, pin.rules)}`);
  const area = areas?.[index];
  if (pins.length > 1 && area) lines.push(reachBindingLine(area, view));
  if (pins.some((pin) => pin.rules.nationalRailOnly?.includes(index))) lines.push("National Rail not modelled: may be quicker");
  lines.push(exact ? "From area centres to the pin" : "Between area centres, not door to door");
  return lines;
}
