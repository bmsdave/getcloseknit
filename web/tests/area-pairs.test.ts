import assert from "node:assert/strict";
import test from "node:test";

import {
  canonicalPairPath, findPair, nameSlug, PAIR_ROW_IDS, pairComplete, pairLead, pairPath, pairRows, pairSlug, relatedPairs,
  type AreaPair, type PairSideData,
} from "../src/lib/area-pairs";
import { DEMO_PAIRS } from "../src/lib/area-pairs-data";
import type { GeographyId } from "../src/lib/contracts";
import type { AreaMarketResponse } from "../src/lib/market";
import { sitemapEntries, PAIR_SITEMAP } from "../src/lib/seo";
import { STANDOUT_TILE_IDS, type AreaStandouts, type StandoutTileId } from "../src/lib/standouts";

const side = (id: string, name: string) => ({ id: `uk:lad:${id}` as GeographyId, name });
const LONDON = { code: "E12000007", name: "London" };
const PAIRS: AreaPair[] = [
  { a: side("E09000019", "Islington"), b: side("E09000012", "Hackney"), region: LONDON, acrossWater: false },
  { a: side("E09000012", "Hackney"), b: side("E09000030", "Tower Hamlets"), region: LONDON, acrossWater: false },
  { a: side("E09000022", "Lambeth"), b: side("E09000033", "Westminster"), region: LONDON, acrossWater: true },
];

test("a name's slug is plain lower case words", () => {
  assert.equal(nameSlug("Kingston upon Thames"), "kingston-upon-thames");
  assert.equal(nameSlug("St. Helens"), "st-helens");
  assert.equal(nameSlug("King's Lynn and West Norfolk"), "kings-lynn-and-west-norfolk");
  assert.equal(nameSlug("Bournemouth, Christchurch and Poole"), "bournemouth-christchurch-and-poole");
});

test("one URL per pair, the names in A–Z order whichever side the API put first", () => {
  assert.equal(pairSlug(PAIRS[0]), "hackney-vs-islington");
  assert.equal(pairPath(PAIRS[0]), "/compare/hackney-vs-islington");
  assert.equal(pairPath({ a: PAIRS[0].b, b: PAIRS[0].a }), "/compare/hackney-vs-islington");
});

test("the reverse order and another case move to the canonical URL; the canonical one stays", () => {
  assert.equal(canonicalPairPath("/compare/islington-vs-hackney"), "/compare/hackney-vs-islington");
  assert.equal(canonicalPairPath("/compare/Hackney-vs-Islington"), "/compare/hackney-vs-islington");
  assert.equal(canonicalPairPath("/Compare/hackney-vs-islington/"), "/compare/hackney-vs-islington");
  assert.equal(canonicalPairPath("/compare/hackney-vs-islington"), null);
  assert.equal(canonicalPairPath("/compare"), null);
  assert.equal(canonicalPairPath("/compare/sitemap.xml"), null);
  assert.equal(canonicalPairPath("/compare/hackney"), null);
  assert.equal(canonicalPairPath("/compare/%E0%A4%A"), null, "a broken escape is no pair");
  assert.equal(canonicalPairPath("/area/lad/E09000012"), null);
});

test("only the API's pairs have a page: neighbours of one region, no other combination", () => {
  assert.equal(findPair(PAIRS, "hackney-vs-islington"), PAIRS[0]);
  assert.equal(findPair(PAIRS, "lambeth-vs-westminster"), PAIRS[2]);
  assert.equal(findPair(PAIRS, "hackney-vs-westminster"), null, "not neighbours");
  assert.equal(findPair(PAIRS, "islington-vs-hackney"), null, "only the canonical order");
  assert.deepEqual(relatedPairs(PAIRS, PAIRS[0]).map(pairSlug), ["hackney-vs-tower-hamlets"]);
  for (const pair of DEMO_PAIRS) assert.equal(pair.region.code, "E12000007");
});

function standouts(id: string, without: StandoutTileId[] = []): AreaStandouts {
  const values: Partial<Record<StandoutTileId, [number, string, number | null, string | null]>> = {
    price: [8788, "£8,800/m²", null, "middle of its neighbourhoods"], safety: [116.4, "More crime than 77%", 23, "per 1,000 residents a year"],
    schools: [66, "66 state schools", 77, "14 Outstanding"], "station-walk": [9, "9 min median", 76, "typical walk"],
    cycling: [26.7, "27 km lanes", 74, "in the borough"], noise: [52.3, "52% over 55 dB", 23, null], nature: [44, "44% green", 29, null],
    air: [23.8, "NO₂ 24 µg/m³", 29, null],
  };
  return {
    schemaVersion: "area-standouts.v1", geographyId: `uk:lad:${id}` as GeographyId, verdict: "", tags: [],
    tiles: STANDOUT_TILE_IDS.map((tileId) => {
      const found = without.includes(tileId) ? undefined : values[tileId];
      return {
        id: tileId, label: tileId, section: "price", topic: tileId, available: !!found, value: found?.[0] ?? null, display: found?.[1] ?? null,
        standing: found?.[2] ?? null, regionPercentile: null, extreme: null, detail: found?.[3] ?? null,
        trend: tileId === "price" ? { percent: -0.8, years: 1 } : null, period: null,
      };
    }),
  } as unknown as AreaStandouts;
}

const market = (flat: number | null, terraced: number | null) => ({
  schemaVersion: "area-market-by-type.v1", available: true, trend: [],
  byType: [{ propertyType: "F", sales: 1200, medianPrice: flat }, { propertyType: "T", sales: 260, medianPrice: terraced }],
}) as unknown as AreaMarketResponse;

const hackney: PairSideData = { standouts: standouts("E09000012"), market: market(525_000, 1_197_500) };

test("a pair is indexable only when both sides have every row", () => {
  const islington: PairSideData = { standouts: standouts("E09000019"), market: market(566_000, 1_455_000) };
  const rows = pairRows(hackney, islington);
  assert.deepEqual(rows.map((row) => row.id), [...PAIR_ROW_IDS]);
  assert.equal(PAIR_ROW_IDS.length, 10);
  assert.equal(pairComplete(rows), true);
  assert.deepEqual(rows[0].cells[0], { text: "£8,800/m²", detail: "down 0.8% a year", bar: 1 });
  assert.equal(rows[1].cells[1]!.text, "£566k · £1.5m");
  assert.equal(rows[4].cells[0]!.text, "Stronger than in 77%");
  // Outside London the cycle lane, green land and air tiles have no figure: noindex, follow.
  const outside: PairSideData = { standouts: standouts("E07000008", ["cycling", "nature", "air"]), market: market(315_000, 496_250) };
  assert.equal(pairComplete(pairRows(hackney, outside)), false);
  assert.equal(pairComplete(pairRows(hackney, { standouts: standouts("E09000019"), market: market(566_000, null) })), false, "no terraced median");
  assert.equal(pairComplete(pairRows(hackney, { standouts: null, market: null })), false);
});

test("the answer line is the pair's own figures", () => {
  const islington = standouts("E09000019");
  islington.tiles[0] = { ...islington.tiles[0], value: 9500, display: "£9,500/m²" };
  islington.tiles[1] = { ...islington.tiles[1], value: 143.2 };
  islington.tiles[2] = { ...islington.tiles[2], value: 50 };
  assert.equal(pairLead(["Hackney", "Islington"], hackney, { standouts: islington, market: null }),
    "Islington costs more per m² (£9,500 against £8,800) and records more crime (143 against 116 per 1,000 a year). Hackney has more state schools (66 against 50).");
});

test("pair URLs in the sitemap are absolute, and its shard is named", () => {
  assert.equal(PAIR_SITEMAP, "/compare/sitemap.xml");
  const [entry] = sitemapEntries("https://getcloseknit.com", [pairPath(PAIRS[0])], "rel-202610280650-prices-england");
  assert.deepEqual(entry, { url: "https://getcloseknit.com/compare/hackney-vs-islington", lastModified: "2026-10-28" });
});
