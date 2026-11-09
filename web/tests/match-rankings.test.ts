import assert from "node:assert/strict";
import test from "node:test";

import type { GeographyId, MatchPack } from "../src/lib/contracts";
import { buildMatchPack } from "../src/lib/matching";
import {
  beatenShare, MATCH_RANKINGS, matchRankingBySlug, matchRankingProfile, onePerBorough, slimMatchPack, weightPercent,
  type MatchRankingPack,
} from "../src/lib/match-rankings";
import { sitemapPaths } from "../src/lib/seo";

const families = matchRankingBySlug("best-areas-for-families")!;
const cheap = matchRankingBySlug("cheap-areas-with-good-transport")!;

test("families are ranked on schools, crime and nature only, never on who lives there", () => {
  assert.deepEqual(families.criteria.map((criterion) => criterion.layer), ["good-schools-nearby", "crime", "nature-score"]);
  const people = /income|deprivation|social|census|ethnic|religion|age|household|people|population/;
  for (const ranking of MATCH_RANKINGS) {
    for (const criterion of ranking.criteria) assert.doesNotMatch(criterion.layer, people, `${ranking.slug} reads ${criterion.layer}`);
  }
  assert.deepEqual(cheap.criteria.map((criterion) => criterion.layer), ["price-per-square-metre", "station-access"]);
});

test("each criterion is a London percentile range, fit 1 at the better end falling to 0 at the other", () => {
  const profile = matchRankingProfile(families);
  assert.equal(profile.schemaVersion, "preference-profile.v2");
  assert.deepEqual(profile.criteria, [
    { kind: "range", layer: "good-schools-nearby", scale: "percentile", min: 100, max: null, softMin: 0, softMax: null },
    { kind: "range", layer: "crime", scale: "percentile", min: null, max: 0, softMin: null, softMax: 100 },
    { kind: "range", layer: "nature-score", scale: "percentile", min: 100, max: null, softMin: 0, softMax: null },
  ]);
  assert.ok(profile.criteria.every((item) => item.kind !== "budget"), "the budget is no criterion");
});

test("the criteria are shown with their weights and every criterion names its source", () => {
  for (const ranking of MATCH_RANKINGS) {
    for (const criterion of ranking.criteria) {
      assert.ok(criterion.label.length > 0 && criterion.column.length > 0);
      assert.match(criterion.source, /\w+: .+/);
    }
  }
  assert.equal(weightPercent(0.611111), "61%");
  assert.equal(weightPercent(null), "—");
});

function area(id: string, rankScore: number, components: [string, number, number][] = []) {
  return {
    geographyId: `uk:lsoa:${id}` as GeographyId, name: id, score: Math.round(rankScore), rankScore,
    components: components.map(([factorId, rawValue, percentile]) => ({ factorId, rawValue, percentile })),
  };
}

const BOROUGH: Record<string, string> = { C1: "Croydon", C2: "Croydon", C3: "Croydon", B1: "Bexley", G1: "Greenwich", B2: "Bexley", R1: "Redbridge", X1: "Nowhere" };
const boroughOf = (id: GeographyId) => {
  const code = id.split(":")[2];
  return BOROUGH[code] && BOROUGH[code] !== "Nowhere" ? { id: `uk:lad:${BOROUGH[code]}`, name: BOROUGH[code] } : null;
};

test("one neighbourhood per borough: Croydon takes one row, not the whole list", () => {
  const pack: MatchRankingPack = {
    weights: [0.75, 0.25], scored: 7,
    areas: [area("C1", 99), area("C2", 98), area("C3", 97.5), area("B1", 96.2), area("X1", 96.1), area("G1", 96), area("B2", 95.9), area("R1", 95)],
  };
  const rows = onePerBorough(cheap, pack, boroughOf);
  assert.deepEqual(rows.map((row) => [row.rank, row.name, row.borough]),
    [[1, "C1", "Croydon"], [2, "B1", "Bexley"], [3, "G1", "Greenwich"], [4, "R1", "Redbridge"]]);
  assert.equal(onePerBorough(cheap, pack, boroughOf, 2).length, 2, "the limit");
});

test("the order is deterministic: ties go to the lower id, whatever order the API sent", () => {
  const areas = [area("G1", 90), area("B2", 90), area("B1", 90), area("C2", 90), area("C1", 90)];
  const first = onePerBorough(cheap, { weights: [], scored: 5, areas }, boroughOf);
  const second = onePerBorough(cheap, { weights: [], scored: 5, areas: [...areas].reverse() }, boroughOf);
  assert.deepEqual(first, second);
  assert.deepEqual(first.map((row) => row.name), ["B1", "C1", "G1"]);
});

test("each cell shows the figure and the share of London it beats", () => {
  const pack: MatchRankingPack = {
    weights: [0.61, 0.28, 0.11], scored: 1,
    areas: [area("C1", 93, [["range:good-schools-nearby", 10, 90], ["range:crime", 18.34, 2], ["range:nature-score", 98, 98]])],
  };
  const [row] = onePerBorough(families, pack, boroughOf);
  assert.deepEqual(row.cells, [
    { value: "10", standing: "more than 90%" },
    { value: "18.3", standing: "less crime than 98%" },
    { value: "98 / 100", standing: "greener than 98%" },
  ]);
  assert.equal(row.fit, 93);
  const missing = onePerBorough(families, { ...pack, areas: [area("C1", 50)] }, boroughOf)[0];
  assert.deepEqual(missing.cells, [null, null, null], "no figure is a gap, never zero");
  assert.equal(beatenShare(cheap.criteria[0], 1), 99);
  assert.equal(cheap.criteria[0].value(4372.9), "£4,370/m²");
});

test("the API's pack is cut to scored areas, its weights read from the criteria echo", () => {
  const pack = {
    schemaVersion: "match-pack.v2", criteria: [{ id: "range:price-per-square-metre", weight: 0.75 }, { id: "range:station-access", weight: 0.25 }],
    values: [
      { geographyId: "uk:lsoa:A", name: "A 001", displayName: "Alpha · E1", score: 80, rankScore: 80.4, excluded: false, components: [] },
      { geographyId: "uk:lsoa:B", name: "B 001", score: null, rankScore: 10, excluded: true, components: [] },
    ],
  } as unknown as MatchPack;
  const slim = slimMatchPack(cheap, pack);
  assert.deepEqual(slim.weights, [0.75, 0.25]);
  assert.equal(slim.scored, 1);
  assert.equal(slim.areas[0].name, "Alpha · E1");
});

test("the demo scorer answers both rankings (the page renders without an API)", () => {
  for (const ranking of MATCH_RANKINGS) {
    const slim = slimMatchPack(ranking, buildMatchPack(matchRankingProfile(ranking)));
    assert.ok(slim.areas.length > 0, ranking.slug);
    assert.equal(slim.weights.length, ranking.criteria.length);
  }
});

test("both ranking pages are in the sitemap", () => {
  const paths = sitemapPaths([]);
  assert.ok(paths.includes("/rankings/best-areas-for-families"));
  assert.ok(paths.includes("/rankings/cheap-areas-with-good-transport"));
});
