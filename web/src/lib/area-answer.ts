/**
 * "Is <area> a good place to live?": the answer card, the intro line and the FAQ of an area page (borough, MSOA,
 * LSOA), and the postcode page's FAQ. Built from the figures the page already has (the area's standouts tiles,
 * api/area_api/standouts.py; the postcode's sales and its area's context). Facts with their rank among the
 * region's areas and their source, never a verdict word; a fact we can't fill says so, and a question we can't
 * answer is left out. Never a home's value: prices are achieved sales and area price bands.
 */
import { formatCrimeRate, monthLabel, type FaqItem } from "./area-pages";
import { regionShare } from "./evidence-format";
import { formatMoney } from "./money-format";
import type { AreaStandouts, StandoutTile, StandoutTileId } from "./standouts";

export type AnswerLevel = "lad" | "msoa" | "lsoa";
export type AnswerFactId = "crime" | "price" | "schools" | "green" | "commute";

export interface AnswerFact {
  id: AnswerFactId;
  label: string;
  /** The figure in words; null when the area has none (`missing` says why). */
  value: string | null;
  /** Its rank among the region's areas in words ("more crime than 54% of London's areas"); null without one. */
  rank: string | null;
  /** What the figure is (a station's name, "typical walk from homes here"); null when the value says it all. */
  detail: string | null;
  /** Why there is no figure, or no rank: "Not published outside London yet", "No London rank yet". */
  missing: string | null;
  /** The tile behind it (the strip draws its standing); null when there is none. */
  tile: StandoutTile | null;
  /** The strip's ends, worse end first ("More crime", "Less crime"). */
  ends: readonly [string, string];
}

export interface AreaAnswer {
  question: string;
  /** One sentence of the facts we have; null with none. */
  lead: string | null;
  /** The newest month ("2026-08") among the sources behind the lead's figures; null when none is dated. */
  asOf: string | null;
  facts: AnswerFact[];
  /** "Ranks among London's areas." */
  rankNote: string;
  /** One source per fact shown, in the facts' order. */
  sources: string[];
}

/** What a level's ranks are among: "London's boroughs", "East of England's councils", "London's areas". */
export function rankUnits(level: AnswerLevel, region: string): string {
  if (level === "lad") return region === "London" ? "London's boroughs" : `${region}'s councils`;
  return `${region}'s ${level === "msoa" ? "areas" : "neighbourhoods"}`;
}

const tileOf = (standouts: AreaStandouts | null, id: StandoutTileId) => standouts?.tiles.find((tile) => tile.id === id) ?? null;
const usable = (tile: StandoutTile | null) => (tile?.available && tile.value !== null ? tile : null);
const capitalise = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** "safer than 65% of London's boroughs" from a standing (100 = the better end). */
function standingRank(tile: StandoutTile, better: string, worse: string, units: string): string | null {
  const standing = tile.standing;
  if (standing === null) return null;
  return standing >= 50 ? `${better} ${regionShare(standing)}% of ${units}` : `${worse} ${regionShare(100 - standing)}% of ${units}`;
}

/** "pricier than 75% of London's areas" from a neutral tile's region percentile. */
function percentileRank(tile: StandoutTile, units: string): string | null {
  const percentile = tile.regionPercentile;
  if (percentile === null) return null;
  return percentile >= 50 ? `pricier than ${regionShare(percentile)}% of ${units}` : `cheaper than ${regionShare(100 - percentile)}% of ${units}`;
}

/** "up 4.1% in a year", "down 1.3% in a year", "unchanged over a year"; null without a trend. */
function trendWords(tile: StandoutTile): string | null {
  const trend = tile.trend;
  if (!trend) return null;
  const span = trend.years === 1 ? "a year" : `${trend.years} years`;
  if (trend.percent === 0) return `unchanged over ${span}`;
  return `${trend.percent > 0 ? "up" : "down"} ${Math.abs(trend.percent)}% in ${span}`;
}

/** "68 state schools" (a borough's own count) or "23 schools within 1.5 km" (around a smaller area). */
function schoolsPhrase(tile: StandoutTile, level: AnswerLevel): string {
  const count = Math.round(tile.value as number).toLocaleString("en-GB");
  if (level === "lad") return `${count} state ${count === "1" ? "school" : "schools"}`;
  const reach = (tile.display ?? "").replace(/^[\d,]+\s*/, "");
  return `${count} ${count === "1" ? "school" : "schools"}${reach ? ` ${reach}` : ""}`;
}

/** "2 Outstanding" from the Schools tile's detail; null when it says something else. */
const outstanding = (tile: StandoutTile) => (tile.detail && /Outstanding$/.test(tile.detail) ? tile.detail : null);

/** The station a tile names ("Bank" from "Bank, zone 1"); null for a typical walk over many homes. */
function stationName(tile: StandoutTile): string | null {
  return tile.detail && !/typical/i.test(tile.detail) ? tile.detail.split(",")[0].trim() || null : null;
}

/** "a 9-minute typical walk to a station", "a 3-minute walk to Bank". */
function commutePhrase(tile: StandoutTile): string {
  const minutes = Math.max(1, Math.round(tile.value as number));
  const station = stationName(tile);
  return station ? `a ${minutes}-minute walk to ${station}` : `a ${minutes}-minute typical walk to a station`;
}

/** The Nature tile says the green share of the land ("41% green"), not the walk to a reserve. */
const greenShare = (tile: StandoutTile) => /green$/.test(tile.display ?? "");

/** Why a tile has no figure: the source covers London only, or nothing is published for this area. */
function missingWords(tile: StandoutTile | null): string {
  return tile?.coverage === "london-only" ? "Not published outside London yet" : "No figure for this area yet";
}

/** "a, b, c, and d" (Oxford comma, as the board reads); "a and b" for two. */
function listWords(parts: readonly string[]): string {
  if (parts.length <= 2) return parts.join(" and ");
  return `${parts.slice(0, -1).join(", ")}, and ${parts.at(-1)}`;
}

/**
 * The answer card: crime, prices, schools, green space and the walk to a station, each with its rank among
 * the region's areas of the same level, from the area's own tiles. `region` names the region the tiles rank
 * within (standouts.rankScope; London when absent).
 */
export function buildAreaAnswer(name: string, standouts: AreaStandouts | null, level: AnswerLevel): AreaAnswer {
  const region = standouts?.rankScope?.name ?? "London";
  const units = rankUnits(level, region);
  const noRank = `No ${region} rank yet`;
  const facts: AnswerFact[] = [];
  const sources: string[] = [];
  const lead: string[] = [];
  const dated: string[] = [];
  const behindLead = (tile: StandoutTile) => { if (tile.period) dated.push(tile.period); };

  const crimeTile = tileOf(standouts, "safety");
  const crime = usable(crimeTile);
  const crimeRank = crime && standingRank(crime, "safer than", "more crime than", units);
  facts.push({
    id: "crime", label: "Crime", tile: crimeTile, ends: ["More crime", "Less crime"],
    value: crime ? `${formatCrimeRate(crime.value as number)} crimes per 1,000 residents a year` : null,
    rank: crimeRank, detail: null, missing: crime ? (crimeRank ? null : noRank) : missingWords(crimeTile),
  });
  if (crime) {
    sources.push(`Crime: police.uk${crime.period ? `, 12 months to ${monthLabel(crime.period)}` : ""}`);
    lead.push(crimeRank ?? `${formatCrimeRate(crime.value as number)} crimes per 1,000 residents a year`);
    behindLead(crime);
  }

  const priceTile = tileOf(standouts, "price");
  const price = usable(priceTile);
  const priceRank = price && percentileRank(price, units);
  const trend = price && trendWords(price);
  facts.push({
    id: "price", label: "Prices", tile: priceTile, ends: ["Cheaper", "Pricier"],
    value: price ? `${(price.display ?? "").replace("/m²", " per m²")}${trend ? `, ${trend}` : ""}` : null,
    rank: priceRank, detail: null, missing: price ? (priceRank ? null : noRank) : missingWords(priceTile),
  });
  if (price) {
    sources.push(`Prices: HM Land Registry${price.period ? ` to ${monthLabel(price.period)}` : ""}, area price bands, never a home's value`);
    lead.push(trend ? `prices ${trend}` : `homes at ${price.display}`);
    behindLead(price);
  }

  const schoolsTile = tileOf(standouts, "schools");
  const schools = usable(schoolsTile);
  const schoolsRank = schools && standingRank(schools, "primaries nearby stronger than in", "primaries nearby weaker than in", units);
  const best = schools && outstanding(schools);
  facts.push({
    id: "schools", label: "Schools", tile: schoolsTile, ends: ["Weaker", "Stronger"],
    value: schools ? `${schoolsPhrase(schools, level)}${best ? `, ${best}` : ""}` : null,
    rank: schoolsRank, detail: null, missing: schools ? (schoolsRank ? null : noRank) : missingWords(schoolsTile),
  });
  if (schools) {
    sources.push("Schools: DfE GIAS, Ofsted");
    lead.push(`${schoolsPhrase(schools, level)}${best ? ` (${best})` : ""}`);
    behindLead(schools);
  }

  const greenTile = tileOf(standouts, "nature");
  const green = usable(greenTile);
  const greenRank = green && standingRank(green, "greener than", "less green than", units);
  // The tile is the green share of the land ("41% green"), or the walk to a nature reserve ("Reserve 6 min").
  const share = green ? greenShare(green) : false;
  facts.push({
    id: "green", label: "Green space", tile: greenTile, ends: ["Less green", "Greener"],
    value: green ? (share ? `${green.display} land` : `${(green.display ?? "").replace(/^Reserve/, "Nature reserve")} walk`) : null,
    rank: greenRank, detail: green && !share ? green.detail : null, missing: green ? (greenRank ? null : noRank) : missingWords(greenTile),
  });
  if (green) sources.push(share ? "Green: Copernicus Sentinel-2, summer 2025" : "Nature reserves: Natural England");

  const walkTile = tileOf(standouts, "station-walk");
  const walk = usable(walkTile);
  const walkRank = walk && standingRank(walk, "a shorter walk than", "a longer walk than", units);
  facts.push({
    id: "commute", label: "Commute", tile: walkTile, ends: ["Longer walk", "Shorter"],
    value: walk ? `${Math.max(1, Math.round(walk.value as number))} min walk to a station` : null,
    rank: walkRank, detail: walk ? (stationName(walk) ? walk.detail : "typical walk from homes here") : null,
    missing: walk ? (walkRank ? null : noRank) : missingWords(walkTile),
  });
  if (walk) {
    sources.push(`Stations: walks along OpenStreetMap paths${walk.period ? `, ${monthLabel(walk.period)}` : ""}${region === "London" ? ". Powered by TfL Open Data" : ""}`);
    lead.push(commutePhrase(walk));
    behindLead(walk);
  }

  return {
    question: `Is ${name} a good place to live?`,
    lead: lead.length > 0 ? `${capitalise(listWords(lead))}.` : null,
    asOf: dated.length > 0 ? dated.reduce((newest, period) => (period > newest ? period : newest)) : null,
    facts,
    rankNote: `Ranks among ${units}.`,
    sources,
  };
}

/**
 * The intro under an area's H1, in that area's own figures (board item 2): the borough's price, crime beside
 * its region and its schools; a smaller area's price, schools and walk to a station. Null with none of them.
 */
export function areaIntro(standouts: AreaStandouts | null, level: AnswerLevel, regionCrime: number | null = null): string | null {
  const region = standouts?.rankScope?.name ?? "London";
  const price = usable(tileOf(standouts, "price"));
  const crime = usable(tileOf(standouts, "safety"));
  const schools = usable(tileOf(standouts, "schools"));
  const walk = usable(tileOf(standouts, "station-walk"));
  const sentences: string[] = [];
  if (price) {
    const trend = trendWords(price);
    sentences.push(`Homes here sell for a typical ${(price.display ?? "").replace("/m²", " per m²")}${trend ? `, ${trend}` : ""}.`);
  }
  if (level === "lad") {
    const parts = [
      crime && `Police record ${formatCrimeRate(crime.value as number)} crimes per 1,000 people a year${regionCrime !== null ? ` (${region} ${formatCrimeRate(regionCrime)})` : ""}`,
      schools && `there ${Math.round(schools.value as number) === 1 ? "is" : "are"} ${schoolsPhrase(schools, level)}`,
    ].filter((part): part is string => Boolean(part));
    if (parts.length > 0) sentences.push(`${capitalise(parts.join(", and "))}.`);
  } else {
    if (schools) sentences.push(`${capitalise(schoolsPhrase(schools, level))}.`);
    if (walk) {
      const station = stationName(walk);
      const minutes = Math.max(1, Math.round(walk.value as number));
      sentences.push(station ? `${station} station is a ${minutes}-minute walk.` : `The typical home is a ${minutes}-minute walk from a station.`);
    }
  }
  return sentences.length > 0 ? sentences.join(" ") : null;
}

/**
 * Up to five questions an area's own tiles answer (safety, cost, schools, station, green space), each leading
 * with its figure; a question without data is left out. `extra` (the borough's deprivation answer) takes the
 * last place when there is room.
 */
export function areaFaq(name: string, standouts: AreaStandouts | null, level: AnswerLevel, extra: readonly FaqItem[] = []): FaqItem[] {
  const answer = buildAreaAnswer(name, standouts, level);
  const fact = (id: AnswerFactId) => answer.facts.find((entry) => entry.id === id && entry.value !== null) ?? null;
  const rank = (entry: AnswerFact) => (entry.rank ? `; ${entry.rank}` : "");
  const items: FaqItem[] = [];

  const crime = fact("crime");
  if (crime?.tile) {
    const period = crime.tile.period ? ` in the 12 months to ${monthLabel(crime.tile.period)}` : " a year";
    items.push({
      id: "safety", question: `Is ${name} safe?`,
      answer: `Police recorded about ${formatCrimeRate(crime.tile.value as number)} crimes for every 1,000 residents${period}${rank(crime)}. `
        + "Figures run high in busy centres where few people live, so visit at different times of day.",
    });
  }
  const price = fact("price");
  if (price?.tile) {
    const trend = trendWords(price.tile);
    items.push({
      id: "price", question: `How much do homes cost in ${name}?`,
      answer: `Homes sold for a typical ${(price.tile.display ?? "").replace("/m²", " per m²")}`
        + `${price.tile.period ? ` in the year to ${monthLabel(price.tile.period)}` : ""}${trend ? `, ${trend}` : ""}${rank(price)}. `
        + "These are area price bands from recorded sales, never a home's value.",
    });
  }
  const schools = fact("schools");
  if (schools?.tile) {
    items.push({
      id: "schools", question: level === "lad" ? `How many schools are there in ${name}?` : `Which schools are near ${name}?`,
      answer: `${capitalise(schools.value as string)}${rank(schools)}. Living nearby doesn't guarantee a place, so check each school's admissions rules.`,
    });
  }
  const commute = fact("commute");
  if (commute?.tile) {
    items.push({
      id: "station", question: `How far is ${name} from a station?`,
      answer: `${capitalise(commutePhrase(commute.tile))}${stationName(commute.tile) ? "" : " from the typical home"}${rank(commute)}. `
        + "Walks are timed along mapped paths, not in a straight line.",
    });
  }
  const green = fact("green");
  if (green?.tile) {
    items.push({
      id: "green", question: `How green is ${name}?`,
      answer: greenShare(green.tile)
        ? `${capitalise(green.value as string)}, from summer satellite images${rank(green)}.`
        : `${capitalise(green.value as string)}${green.detail ? ` to ${green.detail}` : ""}${rank(green)}.`,
    });
  }
  return [...items, ...extra].slice(0, 5);
}

/** What the postcode page knows for its FAQ; every part may be missing. */
export interface PostcodeFaqInput {
  postcode: string;
  areaName: string | null;
  /** The area's region ("London"): what its crime percentile is of. */
  region: string | null;
  lastSale: { price: number; date: string } | null;
  /** The area's middle half of recent sale prices (area price bands, never a home's value). */
  band: { name: string; p25: number; p75: number; sales: number | null; from: string | null; to: string | null } | null;
  crime: { value: number; regionPercentile: number | null } | null;
  /** The flood tile the page shows: the homes' own bands, else the area's land. */
  flood: { value: string; detail: string | null; own: boolean } | null;
  station: { name: string; distance: string; minutes: number } | null;
  schools: { primary: number; secondary: number } | null;
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const monthOf = (date: string) => {
  const [year, month] = date.split("-").map(Number);
  return `${MONTHS[month - 1] ?? ""} ${year}`.trim();
};

/** "higher than most of London" from a region percentile (the postcode page's crime tile words, lower case). */
function crimeVersus(percentile: number | null, region: string | null): string | null {
  if (percentile === null || !Number.isFinite(percentile)) return null;
  const place = region ?? "its region";
  if (percentile >= 60) return `higher than most of ${place}`;
  if (percentile <= 40) return `lower than most of ${place}`;
  return `about average for ${place}`;
}

/**
 * Three to five questions about a postcode, each answered from the page's own figures: price (recorded sales and
 * the area's price band; we never value a home), crime, flood, the nearest station and schools. Fewer than
 * three answers is no FAQ at all.
 */
export function postcodeFaq(input: PostcodeFaqInput): FaqItem[] {
  const { postcode } = input;
  const items: FaqItem[] = [];
  if (input.lastSale || input.band) {
    const last = input.lastSale ? `The last recorded sale here was ${formatMoney(input.lastSale.price)}, in ${monthOf(input.lastSale.date)}. ` : "";
    const band = input.band
      ? `Across ${input.band.name}, homes sold for a middle half of ${formatMoney(input.band.p25)}–${formatMoney(input.band.p75)}`
        + `${input.band.from && input.band.to ? ` from ${monthOf(input.band.from)} to ${monthOf(input.band.to)}` : ""}`
        + `${input.band.sales ? ` (${input.band.sales.toLocaleString("en-GB")} sales)` : ""}. `
      : "";
    items.push({
      id: "price", question: `How much do homes cost in ${postcode}?`,
      answer: `${last}${band}We never value a home: these are achieved prices and area price bands only.`,
    });
  }
  if (input.crime) {
    const versus = crimeVersus(input.crime.regionPercentile, input.region);
    items.push({
      id: "safety", question: `Is ${postcode} safe?`,
      answer: `Police recorded about ${Math.round(input.crime.value)} crimes per 1,000 people a year${input.areaName ? ` in ${input.areaName}` : " nearby"}`
        + `${versus ? `, ${versus}` : ""}. The count includes shops and stations nearby, where few people live, so visit at different times of day.`,
    });
  }
  if (input.flood) {
    const value = input.flood.value.toLowerCase();
    const detail = input.flood.detail ? input.flood.detail.charAt(0).toLowerCase() + input.flood.detail.slice(1) : null;
    const said = input.flood.own
      ? `For the homes here the chance of flooding from rivers and the sea is ${value}${detail ? ` (${detail})` : ""}.`
      : `For ${input.areaName ?? "the area"}'s land the chance of flooding from rivers and the sea is ${value}${detail ? `; ${detail}` : ""}.`;
    items.push({
      id: "flood", question: `What is the flood risk in ${postcode}?`,
      answer: `${said} These are Environment Agency bands, not a record of past floods.`,
    });
  }
  if (input.station) {
    items.push({
      id: "station", question: `How far is ${postcode} from a station?`,
      answer: `${input.station.name} is ${input.station.distance} away, about ${input.station.minutes} minutes on foot. Walking times follow mapped paths, not a straight line.`,
    });
  }
  if (input.schools) {
    items.push({
      id: "schools", question: `Which schools are near ${postcode}?`,
      answer: `${input.schools.primary} state primary and ${input.schools.secondary} state secondary `
        + `${input.schools.primary + input.schools.secondary === 1 ? "school is" : "schools are"} within 1 km. `
        + "Living close doesn't guarantee a place, so check each school's admissions rules.",
    });
  }
  return items.length >= 3 ? items.slice(0, 5) : [];
}
