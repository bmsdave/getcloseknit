import assert from "node:assert/strict";
import test from "node:test";

import {
  DEFAULT_PRIMARY_CRITERIA, DEFAULT_RANK_REQUEST, RANK_SHARE_PREFIX, coverageText, criteriaForPhase, decodeRankShare, encodeRankShare, filterPhase,
  formatRankValue, groupMeasures, measureAbout, mustText, newCriterion, percentileText, pickableMeasures,
  rankRequestBody, withoutPupilMixFilter, type RankRequest, type SchoolRankMeasure,
} from "../src/lib/school-rank";

const REQUEST: RankRequest = {
  criteria: [
    { measure: "ks4-attainment8", weight: 5, direction: "higher", must_min: 40, must_max: null },
    { measure: "absence-overall-percent", weight: 2, direction: "lower", must_min: null, must_max: 6 },
  ],
  pool: "council",
  council: "Ealing",
  region: "E12000007",
  lat: null, lng: null, radius_km: null,
  filter: "t.s_o.out.good",
};

test("issue #197: a ranking request round-trips through #rankschools=", () => {
  const fragment = encodeRankShare(REQUEST);
  assert.ok(fragment.startsWith(RANK_SHARE_PREFIX));
  assert.deepEqual(decodeRankShare(fragment), { status: "ok", request: REQUEST });
});

test("issue #197: unreadable links fail softly; other fragments are none", () => {
  assert.deepEqual(decodeRankShare("#rankschools=v1.!!!"), { status: "failed", request: null });
  assert.deepEqual(decodeRankShare("#rankschools=v1.e30"), { status: "failed", request: null });
  assert.deepEqual(decodeRankShare("#profile=v3.e30"), { status: "none", request: null });
  // A bad weight falls back to 3, an unknown pool to the region; a criterion without a measure is dropped.
  const read = decodeRankShare(encodeRankShare({
    ...DEFAULT_RANK_REQUEST, pool: "moon" as never,
    criteria: [{ measure: "", weight: 1, direction: "higher" }, { measure: "ks2-rwm-expected", weight: 9, direction: "higher" }],
  }));
  assert.equal(read.status, "ok");
  assert.equal(read.request?.pool, "region");
  assert.deepEqual(read.request?.criteria.map((c) => [c.measure, c.weight]), [["ks2-rwm-expected", 3]]);
});

test("issue #197: the POSTed body leaves nulls out so the API's defaults apply", () => {
  assert.deepEqual(JSON.parse(rankRequestBody(REQUEST)), {
    criteria: [
      { measure: "ks4-attainment8", weight: 5, direction: "higher", must_min: 40 },
      { measure: "absence-overall-percent", weight: 2, direction: "lower", must_max: 6 },
    ],
    pool: "council", filter: "t.s_o.out.good", council: "Ealing", region: "E12000007",
  });
});

const MEASURES: SchoolRankMeasure[] = [
  { id: "ks4-attainment8", label: "Attainment 8", unit: "score", kind: "observation", defaultDirection: "higher", pupilMix: false, rankable: true, description: "" },
  { id: "absence-overall-percent", label: "Overall absence", unit: "percent", kind: "observation", defaultDirection: "lower", pupilMix: false, rankable: true, description: "" },
  { id: "census-eal-percent", label: "EAL", unit: "percent", kind: "observation", defaultDirection: "higher", pupilMix: true, rankable: false, description: "" },
];

test("issue #197: the picker offers rankable measures not chosen yet; pupil-mix stays out while withheld", () => {
  assert.deepEqual(pickableMeasures(MEASURES, [{ measure: "ks4-attainment8", weight: 3, direction: "higher" }]).map((m) => m.id),
    ["absence-overall-percent"]);
  assert.deepEqual(newCriterion(MEASURES[1]), { measure: "absence-overall-percent", weight: 3, direction: "lower" });
});

test("issue #197: values read in their unit", () => {
  assert.equal(formatRankValue(62.5, "percent", "ks4-em-grade5"), "62.5%");
  assert.equal(formatRankValue(6120.4, "gbp", "finance-spend-per-pupil"), "£6,120");
  assert.equal(formatRankValue(1.42, "score", "trend-ks4-attainment8"), "+1.4 a year");
  assert.equal(formatRankValue(3, "grade", "ofsted-legacy-overall"), "Good");
  assert.equal(formatRankValue(5, "grade", "ofsted-report-card-lowest"), "Exceptional");
});

test("a chosen phase offers only its own results and swaps measures it has no figures for", () => {
  const measures = ["ks2-rwm-expected", "ks4-attainment8", "trend-ks4-attainment8", "absence-overall-percent"].map((id) => ({
    id, label: id, unit: "score", kind: "observation", defaultDirection: "higher" as const, pupilMix: false, rankable: true, description: "",
  }));
  assert.deepEqual(pickableMeasures(measures, [], "primary").map((m) => m.id), ["ks2-rwm-expected", "absence-overall-percent"]);
  assert.deepEqual(pickableMeasures(measures, [], "secondary").map((m) => m.id),
    ["ks4-attainment8", "trend-ks4-attainment8", "absence-overall-percent"]);
  assert.equal(pickableMeasures(measures, []).length, 4);
  assert.equal(filterPhase(["primary"]), "primary");
  assert.equal(filterPhase(["primary", "secondary"]), null);
  // Secondary to Primary: Attainment 8 and Progress 8 rank no primary, so the primary first ranking replaces them.
  assert.deepEqual(criteriaForPhase(DEFAULT_RANK_REQUEST.criteria, "primary"), DEFAULT_PRIMARY_CRITERIA);
  assert.deepEqual(criteriaForPhase(DEFAULT_PRIMARY_CRITERIA, "secondary"), DEFAULT_RANK_REQUEST.criteria);
  // Criteria that fit the phase (or All) are kept.
  const own = [{ measure: "absence-overall-percent", weight: 4, direction: "lower" as const }];
  assert.deepEqual(criteriaForPhase(own, "primary"), own);
  assert.deepEqual(criteriaForPhase(DEFAULT_RANK_REQUEST.criteria, null), DEFAULT_RANK_REQUEST.criteria);
});

test("board D1: a near pool's point goes into a share link rounded to about 100 m", () => {
  const near: RankRequest = { ...REQUEST, pool: "near", council: null, lat: 51.531234, lng: -0.123987, radius_km: 1.5 };
  const read = decodeRankShare(encodeRankShare(near));
  assert.equal(read.request?.pool, "near");
  assert.deepEqual([read.request?.lat, read.request?.lng, read.request?.radius_km], [51.531, -0.124, 1.5]);
  // The ranking itself asks with the exact point.
  assert.equal(JSON.parse(rankRequestBody(near)).lat, 51.531234);
});

test("board D2: a must range reads as a tag in the measure's unit", () => {
  assert.equal(mustText({ measure: "ks4-attainment8", must_min: 60, must_max: null }, "score"), "Must be at least 60");
  assert.equal(mustText({ measure: "absence-overall-percent", must_min: null, must_max: 6 }, "percent"), "Must be at most 6%");
  assert.equal(mustText({ measure: "ks4-attainment8", must_min: 40, must_max: 60 }, "score"), "Must be 40 to 60");
  assert.equal(mustText({ measure: "ks4-attainment8" }, "score"), null);
});

test("board D3: a row ranked without every figure says how much weight it has", () => {
  const criteria = [{ weight: 5, withheld: false }, { weight: 3, withheld: false }, { weight: 2, withheld: false }, { weight: 4, withheld: true }];
  const part = (weight: number) => ({ measure: "m", value: 1, year: null, cohortSize: null, sourceRelease: null, percentile: 50, weight });
  assert.equal(coverageText({ parts: [part(5), part(2)], missing: ["ks4-progress8"] }, criteria), "7 of 10 weight");
  assert.equal(coverageText({ parts: [part(5), part(3), part(2)], missing: [] }, criteria), null);
});

test("board D4: each part's percentile in the pool as an ordinal", () => {
  assert.deepEqual([97.8, 1, 2, 3, 11, 12, 13, 21, 100].map(percentileText), ["98th", "1st", "2nd", "3rd", "11th", "12th", "13th", "21st", "100th"]);
});

test("board D5: Phase Primary starts on reading, writing and maths, reading progress and absence", () => {
  assert.deepEqual(DEFAULT_PRIMARY_CRITERIA.map((c) => [c.measure, c.weight]),
    [["ks2-rwm-expected", 5], ["ks2-reading-progress", 3], ["absence-overall-percent", 2]]);
});

test("board D6: Show 50 more asks for a longer list, never past 200", () => {
  assert.equal(JSON.parse(rankRequestBody(REQUEST)).limit, undefined);
  assert.equal(JSON.parse(rankRequestBody(REQUEST, { limit: 100 })).limit, 100);
  assert.equal(JSON.parse(rankRequestBody(REQUEST, { limit: 250 })).limit, 200);
});

test("board D7: the picker groups measures by kind in a fixed order", () => {
  const measure = (id: string, kind: string): SchoolRankMeasure => ({
    id, label: id, unit: "percent", kind, defaultDirection: "higher", pupilMix: false, rankable: true, description: "",
  });
  const groups = groupMeasures([
    measure("finance-spend-per-pupil", "finance"), measure("absence-overall-percent", "observation"), measure("ks4-attainment8", "observation"),
    measure("trend-ks4-attainment8", "trend"), measure("workforce-pupils-per-teacher", "workforce"), measure("pupils", "observation"),
    measure("census-eal-percent", "observation"),
  ]);
  // Its description under the row, without the label it repeats.
  assert.equal(measureAbout({ label: "Attainment 8", description: "Attainment 8, the latest published year." }), "The latest published year.");
  assert.equal(measureAbout({ label: "Pupils per teacher", description: "Full-time-equivalent pupils." }), "Full-time-equivalent pupils.");
  assert.deepEqual(groups.map((group) => [group.label, group.measures.map((m) => m.id)]), [
    ["Results", ["ks4-attainment8"]], ["Trends", ["trend-ks4-attainment8"]], ["Attendance", ["absence-overall-percent"]],
    ["Staff", ["workforce-pupils-per-teacher"]], ["Money", ["finance-spend-per-pupil"]], ["Capacity", ["pupils"]], ["Pupils", ["census-eal-percent"]],
  ]);
});

test("board D8: Progress 8 and value added are signed; an FSM filter is dropped while pupil mix does not rank", () => {
  assert.equal(formatRankValue(0.98, "progress", "ks4-progress8"), "+0.98");
  assert.equal(formatRankValue(-0.31, "progress", "ks5-alevel-va"), "-0.31");
  assert.equal(formatRankValue(0, "progress", "ks2-reading-progress"), "0.00");
  assert.equal(withoutPupilMixFilter("t.s_m.fsm.30"), "t.s");
  assert.equal(withoutPupilMixFilter("m.fsm.30"), "on");
  assert.equal(withoutPupilMixFilter("t.s_m.a8.50"), "t.s_m.a8.50");
  const withFsm = { ...REQUEST, filter: "t.s_m.fsm.30" };
  assert.equal(JSON.parse(rankRequestBody(withFsm, { pupilMixRanked: false })).filter, "t.s");
  assert.equal(JSON.parse(rankRequestBody(withFsm, { pupilMixRanked: true })).filter, "t.s_m.fsm.30");
});
