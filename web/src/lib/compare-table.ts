/**
 * /compare (Compare v2): one kind at a time, never mixed. Places (areas, districts and boroughs side
 * by side), Schools or Homes; cafés, gyms and other places are never compared. Pure: the page loads
 * each column's payload and this turns them into rows; the best value of a row is marked only where
 * "better" has one direction and the values differ. A missing figure stays "—", never a guess.
 */
import { areaDisplayName } from "./area-labels";
import type { AreaProfileResponse, GeographyId, MatchPack, PreferenceProfile } from "./contracts";
import { searchItems } from "./match-search";
import type { PropertyProfile } from "./property-profile";
import { shortPounds } from "./property-profile";
import {
  formatDistance, formatMeasure, offeredGroups, offeredText, ofstedStanding, schoolPath, shownPlaces, straightLineKm, type SchoolCard,
} from "./school-card";
import { assessPilotAdmissions, DISTANCE_INSUFFICIENT_EXPLANATION, DISTANCE_PRIORITY_GROUP, type PriorityCutoff } from "./school-evidence";
import { PRICE_TILE_SOURCE, type AreaStandouts, type StandoutTileId } from "./standouts";

export type CompareKind = "places" | "schools" | "homes";

export const COMPARE_KINDS: readonly { id: CompareKind; label: string }[] = [
  { id: "places", label: "Places" },
  { id: "schools", label: "Schools" },
  { id: "homes", label: "Homes" },
];

export const MAX_COMPARE_COLUMNS = 4;
/** Schools take six: a London secondary application lists up to six. */
export const MAX_COMPARE_SCHOOLS = 6;

export function maxCompareColumns(kind: CompareKind): number {
  return kind === "schools" ? MAX_COMPARE_SCHOOLS : MAX_COMPARE_COLUMNS;
}

const ID_PATTERNS: Record<CompareKind, RegExp> = {
  places: /^uk:(lsoa|msoa|lad):E\d{8}$/,
  schools: /^\d{6}$/,
  homes: /^\d{1,12}$/,
};

export function isCompareKind(value: unknown): value is CompareKind {
  return value === "places" || value === "schools" || value === "homes";
}

/** The ids a kind accepts, in order, once each, at most four (six schools). */
export function cleanCompareIds(kind: CompareKind, ids: readonly string[]): string[] {
  return [...new Set(ids.filter((id) => ID_PATTERNS[kind].test(id)))].slice(0, maxCompareColumns(kind));
}

export function compareHref(kind: CompareKind, ids: readonly string[]): string {
  const clean = cleanCompareIds(kind, ids);
  return `/compare?kind=${kind}${clean.length ? `&ids=${clean.map(encodeURIComponent).join(",")}` : ""}`;
}

/**
 * ?kind=…&ids=a,b from the page's search params (Places when the kind is missing or unknown). ?areas= (the brief's
 * word) is read as ids, and an old uk:borough: id as its uk:lad: one.
 */
export function parseCompareQuery(params: Record<string, string | string[] | undefined>): { kind: CompareKind; ids: string[] } {
  const first = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value) ?? "";
  const kind = isCompareKind(first(params.kind)) ? first(params.kind) as CompareKind : "places";
  const given = first(params.ids) || first(params.areas);
  const ids = given.split(",").map((id) => id.trim().replace(/^uk:borough:/, "uk:lad:")).filter(Boolean);
  return { kind, ids: cleanCompareIds(kind, ids) };
}

export interface CompareColumn {
  id: string;
  name: string;
  /** "Area", "Borough", "Primary school", "Flat". */
  tag: string;
  href: string | null;
  /** Areas: the postcode district (for the homes-for-sale links); absent for schools and homes. */
  outcode?: string | null;
}

export interface CompareCell {
  text: string;
  best: boolean;
  /** 0–1 against the row's largest value, for a satin bar; null: no bar. */
  bar: number | null;
  /** A small second line: "London 72%". */
  note?: string;
  /** The text links here (a council's own admissions page). */
  href?: string;
  /** 0–1 on the bar's scale: where home falls. */
  tick?: number;
}

export interface CompareRow {
  label: string;
  cells: CompareCell[];
  /** Where the row's figures come from, shown on hover (the Price row: PRICE_TILE_SOURCE). */
  note?: string;
  /** A heading over this row and the ones after it. */
  section?: string;
}

export interface CompareTable {
  kind: CompareKind;
  columns: CompareColumn[];
  rows: CompareRow[];
  /** Definitions and caveats under the table. */
  notes?: string[];
}

type Better = "low" | "high" | null;
interface Value { text: string; value: number | null }

const NONE: Value = { text: "—", value: null };
export const NO_CRIME_DATA = "No crime data";

/**
 * One row: the best cell (lowest or highest) when at least two values differ; bars when asked for. A longer
 * bar is always the better value, so on a lower-is-better row (price, minutes, metres) the lowest has the full bar
 * and each other is lowest ÷ its value; a row with no better side draws value ÷ largest.
 */
export function compareRow(label: string, better: Better, bars: boolean, values: readonly Value[]): CompareRow {
  const numbers = values.map((entry) => entry.value).filter((value): value is number => value !== null);
  const differ = numbers.length >= 2 && numbers.some((value) => value !== numbers[0]);
  const target = better && differ ? (better === "low" ? Math.min(...numbers) : Math.max(...numbers)) : null;
  const max = numbers.length ? Math.max(...numbers) : 0;
  const min = numbers.length ? Math.min(...numbers) : 0;
  const barred = bars && max > 0 && numbers.every((value) => value >= 0);
  const length = (value: number) => (better === "low" ? (value === min ? 1 : min / value) : value / max);
  return {
    label,
    cells: values.map((entry) => ({
      text: entry.text,
      best: target !== null && entry.value === target,
      bar: barred && entry.value !== null ? Math.max(0.06, length(entry.value)) : null,
    })),
  };
}

/**
 * A bar's colour says who wins its row, not which column it sits in. The winner's bar
 * is --chart-good; every other bar, and every bar in a row with no winner, is --chart-neutral.
 */
export function barColour(best: boolean): string {
  return best ? "var(--chart-good)" : "var(--chart-neutral)";
}

/** Rows whose every cell is "—" say nothing and are left out. */
function known(rows: CompareRow[]): CompareRow[] {
  return rows.filter((row) => row.cells.some((cell) => cell.text !== NONE.text));
}

// ---- Places ------------------------------------------------------------------------------------

// "District" is a postcode district's word: an MSOA is a neighbourhood, a LAD outside London a council.
const CARRIER_TAGS: Record<string, string> = { lsoa: "Area", msoa: "Neighbourhood", lad: "Borough" };

/** The column's level, then the region its ranks are within ("Neighbourhood · North West"): the rows' frame. */
function placeTag(id: GeographyId, region: string | null | undefined): string {
  const [, carrier, code] = id.split(":");
  const level = carrier === "lad" && !code.startsWith("E09") ? "Council" : CARRIER_TAGS[carrier] ?? "Area";
  return region ? `${level} · ${region}` : level;
}

export interface PlaceColumnInput {
  id: GeographyId;
  /** The name people use, when the caller knows it ("Highbury · N5"). */
  name?: string | null;
  profile: AreaProfileResponse | null;
  /** Its postcode district, for the homes-for-sale links. */
  outcode?: string | null;
  /** The area page's 12 tiles (neighbourhoods and boroughs); null or absent for a district. */
  standouts?: AreaStandouts | null;
}

function metric(profile: AreaProfileResponse | null, id: string): number | null {
  const value = profile?.metrics.find((entry) => entry.metricId === id)?.value;
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** "£9.8k" per m²; "£850" below a thousand. */
const perUnit = (n: number) => (n >= 1000 ? `£${(n / 1000).toFixed(1)}k` : `£${Math.round(n)}`);

const value = (number: number | null, text: (n: number) => string): Value => (number === null ? NONE : { text: text(number), value: number });

/**
 * A row in the area page's tile words. With every area's tile, the best is the one its London standing calls better
 * (100 = the better end: safer, quieter, nearer a station, more schools); a tile's display has no raw figure to rank
 * by. Otherwise (a district, no tiles) each cell is its profile's figure, ranked `fallback`.
 */
function tileRow(label: string, id: StandoutTileId, inputs: readonly PlaceColumnInput[], fallback: "low" | "high",
  byFigure: (input: PlaceColumnInput, index: number) => Value, byStanding = true): CompareRow {
  const tiles = inputs.map((input) => input.standouts?.tiles.find((tile) => tile.id === id));
  if (byStanding && tiles.every((tile) => tile?.available && tile.display && tile.standing !== null)) {
    return compareRow(label, "high", true, tiles.map((tile) => ({ text: tile!.display!, value: tile!.standing })));
  }
  return compareRow(label, fallback, true, inputs.map(byFigure));
}

/** The schools tile's count: its figure, else the number its words start with ("26 within 1.5 km"). */
function schoolCount(input: PlaceColumnInput): number | null {
  const tile = input.standouts?.tiles.find((entry) => entry.id === "schools");
  if (typeof tile?.value === "number") return tile.value;
  const count = /^(\d+)/.exec(tile?.display ?? "")?.[1];
  return count === undefined ? null : Number(count);
}

export function placesTable(inputs: readonly PlaceColumnInput[]): CompareTable {
  const columns = inputs.map((input) => {
    const carrier = input.id.split(":")[1];
    const code = input.id.split(":")[2];
    const region = input.standouts?.rankScope?.name ?? input.profile?.rankScope?.name;
    return { id: input.id, name: input.name || areaDisplayName(input.profile) || code, tag: placeTag(input.id, region), href: `/area/${carrier}/${code}`, outcode: input.outcode ?? null };
  });
  const ranks = inputs.map((input) => input.profile?.regionRanks ?? null);
  // The area page's own tile words ("Safer than 62%", "14 within 1.5 km", "38% over 55 dB"), so Compare and the
  // area page never disagree; a row ranks by the tile's figure (crime rate, count, minutes, share at 55 dB+). An area
  // without tiles (a district) shows its profile's figure in the same units.
  const cell = (index: number, id: StandoutTileId, fallback: number | null, words: (n: number) => string): Value => {
    const tile = inputs[index].standouts?.tiles.find((entry) => entry.id === id);
    if (tile?.available && tile.display) return { text: tile.display, value: typeof tile.value === "number" ? tile.value : fallback };
    return value(fallback, words);
  };
  const share = (input: PlaceColumnInput) => {
    const any55 = input.profile?.noise?.any55Share ?? null;
    return any55 === null ? null : Math.round(any55 * 100);
  };
  const rows = [
    { ...compareRow("Price", "low", true, inputs.map((input, index) =>
      cell(index, "price", metric(input.profile, "price-per-square-metre"), (n) => `${perUnit(n)}/m²`))), note: PRICE_TILE_SOURCE },
    tileRow("Safety", "safety", inputs, "low", (input, index) => {
      const shown = cell(index, "safety", metric(input.profile, "crime"), (n) => `${n.toFixed(1)} / 1,000`);
      // A Safety tile with no value: the police publish no crime data there (Greater Manchester), never a blank.
      const tile = input.standouts?.tiles.find((entry) => entry.id === "safety");
      return shown.value === null && tile && !tile.available ? { text: NO_CRIME_DATA, value: null } : shown;
    }),
    // "26 within 1.5 km" beats "20 within 1.5 km": ranked by the count it shows, not the schools standing
    // (a London rank of school results, which can call the area with fewer schools better).
    tileRow("Schools", "schools", inputs, "high", (_input, index) => cell(index, "schools", schoolCount(inputs[index]), String), false),
    tileRow("Station walk", "station-walk", inputs, "low", (_input, index) =>
      cell(index, "station-walk", ranks[index]?.gettingAround?.value ?? null, (n) => `${Math.round(n)} min`)),
    tileRow("Noise", "noise", inputs, "low", (input, index) => cell(index, "noise", share(input), (n) => `${n}% over 55 dB`)),
    compareRow("Park", "low", true, ranks.map((rank) => value(rank?.greenSpace?.value ?? null, formatDistance))),
  ];
  return { kind: "places", columns, rows: known(rows) };
}

/**
 * CUJ03 step 2: the household's search on top of the areas' rows: its match score first
 * (0–100, "Out" for an area failing a Must), then after Schools one row per place it travels to (door-to-door
 * minutes as the search scored them). No pack (no search, or still loading): the rows as they are.
 */
export function withSearchRows(table: CompareTable, pack: MatchPack | null, profile: PreferenceProfile): CompareRow[] {
  if (table.kind !== "places" || !pack) return table.rows;
  const results = table.columns.map((column) => pack.values.find((entry) => entry.geographyId === column.id) ?? null);
  const match = compareRow("Match", "high", true, results.map((result) => {
    if (!result) return NONE;
    if (result.excluded) return { text: "Out", value: null };
    return result.score === null ? NONE : { text: String(result.score), value: result.score };
  }));
  const places = searchItems(profile).flatMap((item) => (item.criterion.kind !== "place" ? [] : [
    compareRow(item.criterion.label, "low", true, results.map((result) => {
      const component = result?.components.find((entry) => entry.factorId === item.id);
      return component ? { text: `${Math.round(component.rawValue)} min`, value: Math.round(component.rawValue) } : NONE;
    })),
  ]));
  // After Schools (or Safety, or Price when a row is left out for want of figures): the trips sit with the area's basics.
  const after = ["Schools", "Safety", "Price"].map((label) => table.rows.findIndex((row) => row.label === label)).find((at) => at >= 0) ?? -1;
  return known([match, ...table.rows.slice(0, after + 1), ...places, ...table.rows.slice(after + 1)]);
}

// ---- Schools -----------------------------------------------------------------------------------

const PHASES: Record<string, string> = { primary: "Primary", secondary: "Secondary" };
/** The entry point a parent applies for. */
const MAIN_ENTRY: Record<string, string> = { primary: "reception", secondary: "year7" };
/** Year rows under "Last distance offered": the newest four any of the schools has. */
const OFFERED_YEARS = 4;

export const LAST_OFFERED_NOTE = "Last distance offered: the furthest child offered a place under the distance rule. Not a catchment: it changes every year.";
/** The card's words for a result it has no figure for. */
const NOT_ENOUGH = "Not enough data";
export const HOME_NOTE = "From home: the straight line from your postcode's centre to the school, not from your door.";
/** Under a table with both primary and secondary schools: their results and entry years are not alike. */
export const MIXED_PHASE_NOTE = "Primary and secondary measure different things.";

/** One school as the comparison reads it: small enough for the browser, which adds the home rows. */
export interface SchoolCompareInput {
  urn: string;
  name: string;
  tag: string;
  /** [lon, lat]; null when unknown. */
  at: [number, number] | null;
  ofsted: Value;
  pupils: number | null;
  /**
   * Headline results; `region` is the region's median as the card prints it ("London 72%"); `unranked` the card's
   * reason a figure has no percentile ("Small cohort: 12 pupils in 2024/25 (under 30)").
   */
  results: { measure: string; label: string; text: string; percentile: number | null; region: string | null; unranked?: string | null }[];
  /** Last distance offered at the main entry point, newest first; null when no council publishes it. */
  offered: { council: string; sourceUrl: string; rows: { year: string; metres: number | null; text: string; method: string | null }[] } | null;
}

function ofstedValue(card: SchoolCard): Value {
  const standing = ofstedStanding(card.history.inspections);
  if (!standing) return NONE;
  // Legacy grades rank 1 (Outstanding) to 4; report cards have no single grade, so no "best".
  if (standing.kind === "legacy") return { text: standing.grade, value: 5 - standing.overall };
  return { text: "Report card", value: null };
}

export function schoolCompareInput(urn: string, card: SchoolCard | null): SchoolCompareInput {
  if (!card) return { urn, name: `School ${urn}`, tag: "School", at: null, ofsted: NONE, pupils: null, results: [], offered: null };
  const { phase, latitude, longitude } = card.school;
  const groups = offeredGroups(card.admissions.lastOffered);
  const main = groups.find((group) => group.entryPoint === MAIN_ENTRY[phase] && group.site === "main")
    ?? groups.find((group) => group.entryPoint === MAIN_ENTRY[phase]) ?? groups[0];
  return {
    urn,
    name: card.school.name,
    tag: PHASES[phase] ?? "School",
    at: Number.isFinite(latitude) && Number.isFinite(longitude) ? [longitude, latitude] : null,
    ofsted: ofstedValue(card),
    pupils: card.details.pupils,
    // Every figure the card prints, a small cohort's too (unranked, with the card's reason), so both agree.
    results: card.kpis.filter((kpi) => kpi.value !== null && kpi.valueText && kpi.valueText !== NOT_ENOUGH).map((kpi) => {
      const unit = card.history.measures.find((entry) => entry.id === kpi.measure)?.unit ?? null;
      // The region's median to the school's own precision, as the card prints it.
      const median = kpi.regionMedian !== null ? formatMeasure(kpi.regionMedian, unit, shownPlaces(kpi.valueText)) : null;
      const region = median === null ? null : `${kpi.scope ?? "London"} ${median}`;
      const unranked = kpi.percentile === null ? kpi.missingReason ?? NOT_ENOUGH : null;
      return { measure: kpi.measure, label: kpi.label, text: kpi.valueText, percentile: kpi.percentile, region, unranked };
    }),
    offered: main ? {
      council: main.council,
      sourceUrl: main.rows[0].sourceUrl,
      rows: main.rows.map((row) => ({ year: row.academicYear, metres: row.distanceMetres, text: offeredText(row), method: row.measurementMethod })),
    } : null,
  };
}

/** A group's rows that say something, the first carrying the group's heading. */
function section(title: string, rows: CompareRow[]): CompareRow[] {
  return known(rows).map((row, index) => (index === 0 ? { ...row, section: title } : row));
}

/** A result: the school's figure, the region's median under it, the bar its place in the region (percentile). */
function resultsRow(label: string, results: readonly (SchoolCompareInput["results"][number] | undefined)[]): CompareRow {
  // Best by percentile: measures differ in units, the percentile reads the same way.
  const row = compareRow(label, "high", false, results.map((result) => (result ? { text: result.text, value: result.percentile } : NONE)));
  return {
    ...row,
    cells: row.cells.map((cell, index) => {
      const result = results[index];
      if (!result) return cell;
      return {
        ...cell,
        ...(result.region || result.unranked ? { note: [result.region, result.unranked].filter(Boolean).join(" · ") } : {}),
        bar: result.percentile !== null ? Math.max(0.06, result.percentile / 100) : null,
      };
    }),
  };
}

/**
 * Home against the years shown, in school-evidence's words: "2 of 3 years" inside a past last distance
 * offered, never a chance or a place. Councils measuring differently across years: "Rules differ".
 */
function homeInside(input: SchoolCompareInput, home: number | null, years: readonly string[]): Value {
  const offered = input.offered;
  if (home === null || !offered) return NONE;
  const published = offered.rows.filter((row) => years.includes(row.year) && row.metres !== null);
  if (published.length === 0) return NONE;
  const method = published.find((row) => row.method)?.method ?? "unstated";
  const cutoffs: PriorityCutoff[] = published.map((row) => ({
    academicYear: row.year, priorityGroup: DISTANCE_PRIORITY_GROUP, distanceMetres: row.metres,
    measurementMethod: row.method ?? method, sourceUrl: offered.sourceUrl, sourceRelease: "",
  }));
  const assessment = assessPilotAdmissions(cutoffs, home);
  if (assessment.conflicting) return { text: "Rules differ", value: null };
  return { text: `${assessment.yearsWithin} of ${assessment.yearsObserved} years`, value: null };
}

/**
 * Up to six schools side by side: Ofsted, results against the region, the last distance offered by year
 * on one scale and, once a home postcode is given, the straight line from it (a tick on every year's bar)
 * and how many of those years it fell inside. Never eligibility: the notes say so under the table.
 */
export function schoolsTable(inputs: readonly SchoolCompareInput[], home: readonly [number, number] | null = null): CompareTable {
  const columns = inputs.map((input) => ({ id: input.urn, name: input.name, tag: input.tag, href: schoolPath(input.urn) }));
  // Headline results as each card names them; a measure one school lacks shows "—".
  const measures = [...new Map(inputs.flatMap((input) => input.results).map((result) => [result.measure, result.label]))];
  const fromHome = inputs.map((input) => (home && input.at ? straightLineKm(home, input.at) * 1000 : null));
  const years = [...new Set(inputs.flatMap((input) => input.offered?.rows.map((row) => row.year) ?? []))].sort().reverse().slice(0, OFFERED_YEARS);
  const offered = inputs.map((input) => new Map((input.offered?.rows ?? []).map((row) => [row.year, row])));
  // One scale for every year and home, so bars read alike down a column and across a row.
  const scale = Math.max(1, ...fromHome.map((metres) => metres ?? 0),
    ...offered.flatMap((byYear) => years.map((year) => byYear.get(year)?.metres ?? 0)));
  const yearRows = years.map((year): CompareRow => ({
    label: year,
    cells: inputs.map((_, index): CompareCell => {
      const row = offered[index].get(year);
      if (!row) return { text: NONE.text, best: false, bar: null };
      const bar = row.metres !== null ? Math.max(0.06, row.metres / scale) : null;
      const you = fromHome[index];
      return { text: row.text, best: false, bar, ...(bar !== null && you !== null ? { tick: Math.min(1, you / scale) } : {}) };
    }),
  }));
  const rows = [
    ...known([
      compareRow("Ofsted", "high", false, inputs.map((input) => input.ofsted)),
      compareRow("Pupils", null, false, inputs.map((input) => value(input.pupils, (n) => n.toLocaleString("en-GB")))),
    ]),
    ...section("Results", measures.map(([measure, label]) =>
      resultsRow(label, inputs.map((input) => input.results.find((result) => result.measure === measure))))),
    ...section("Last distance offered", [
      // No direction, so no Best: next to admissions rows the nearest would read as "best chance".
      ...(home ? [compareRow("From home", null, false, fromHome.map((metres) => value(metres, formatDistance)))] : []),
      ...yearRows,
      ...(home ? [compareRow("Home inside", null, false, inputs.map((input, index) => homeInside(input, fromHome[index], years)))] : []),
      {
        label: "Source",
        cells: inputs.map((input): CompareCell => (input.offered
          ? { text: input.offered.council, best: false, bar: null, href: input.offered.sourceUrl }
          : { text: NONE.text, best: false, bar: null })),
      },
    ]),
  ];
  const tags = new Set(inputs.map((input) => input.tag));
  const notes = [
    ...(tags.has(PHASES.primary) && tags.has(PHASES.secondary) ? [MIXED_PHASE_NOTE] : []),
    ...(years.length > 0 ? [LAST_OFFERED_NOTE] : []),
    ...(home ? [HOME_NOTE, DISTANCE_INSUFFICIENT_EXPLANATION] : []),
  ];
  return { kind: "schools", columns, rows, notes };
}

// ---- Homes -------------------------------------------------------------------------------------

const EPC_ORDER = ["G", "F", "E", "D", "C", "B", "A"];

function homeType(profile: PropertyProfile): string {
  return [profile.facts.builtForm, profile.facts.propertyType].filter(Boolean).join(" ").trim() || "Home";
}

export function homesTable(homes: readonly { uprn: string; profile: PropertyProfile | null }[]): CompareTable {
  const columns = homes.map(({ uprn, profile }) => ({
    id: uprn,
    name: profile?.displayAddress.split(",")[0] ?? `Home ${uprn}`,
    tag: profile?.facts.propertyType ?? "Home",
    href: `/property/${uprn}`,
  }));
  const rows = [
    compareRow("Type", null, false, homes.map(({ profile }) => (profile ? { text: homeType(profile), value: null } : NONE))),
    compareRow("Size", "high", true, homes.map(({ profile }) =>
      value(profile?.facts.floorAreaSquareMetres ?? null, (n) => `${Math.round(n)} m²`))),
    compareRow("EPC", "high", false, homes.map(({ profile }) => {
      const rating = profile?.facts.energyRating ?? null;
      const rank = rating ? EPC_ORDER.indexOf(rating.toUpperCase()) : -1;
      return rating ? { text: rating.toUpperCase(), value: rank < 0 ? null : rank } : NONE;
    })),
    compareRow("Tenure", null, false, homes.map(({ profile }) => (profile?.facts.tenure ? { text: profile.facts.tenure, value: null } : NONE))),
    // A recorded sale is a fact with its date; never an estimate for the home today.
    compareRow("Last sale", null, false, homes.map(({ profile }) => {
      const sale = profile?.sales[0];
      return sale ? { text: `${shortPounds(sale.price)} · ${sale.date.slice(0, 4)}`, value: null } : NONE;
    })),
    compareRow("Sale position", null, false, homes.map(({ profile }) => {
      const position = profile?.areaPrices.position;
      return position ? { text: position.bandWords, value: null } : NONE;
    })),
    compareRow("Area prices", null, false, homes.map(({ profile }) => {
      const range = profile?.areaPrices.range;
      return range ? { text: `${shortPounds(range.p25)}–${shortPounds(range.p75)}`, value: null } : NONE;
    })),
  ];
  return { kind: "homes", columns, rows: known(rows) };
}
