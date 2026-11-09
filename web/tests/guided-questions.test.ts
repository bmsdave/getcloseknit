import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { assertZones, METRIC_IDS } from "../src/lib/contracts";
import { CUSTOM_PRESETS } from "../src/lib/custom-presets";
import { DEFAULT_PROFILE } from "../src/lib/fixtures";
import { agentArguments, GUIDED_QUESTIONS, guidedProfile, guidedQuestionsFor, guidedQuestionsJson } from "../src/lib/guided-questions";
import { liveChips } from "../src/lib/match-ranges";
import { searchCriteria } from "../src/lib/match-search";

const answers = GUIDED_QUESTIONS.flatMap((question) => question.answers ?? []);

test("every answer asks for something we can score", () => {
  const chips = new Set(liveChips().map((chip) => chip.id));
  const presets = new Set(CUSTOM_PRESETS.map((preset) => preset.criterion.id));
  // Published metrics the site's short list leaves out: My match reads them through /api/v1/match-criteria.
  const metrics = new Set<string>([...METRIC_IDS, "green-share", "woodland-share"]);
  for (const answer of answers) {
    for (const chip of answer.chips ?? []) assert.ok(chips.has(chip), `no chip ${chip}`);
    for (const preset of answer.presets ?? []) assert.ok(presets.has(preset), `no preset ${preset}`);
    for (const layer of answer.layers ?? []) assert.ok(metrics.has(layer), `no layer ${layer}`);
  }
});

test("ids are unique and a condition names a real answer", () => {
  const ids = GUIDED_QUESTIONS.map((question) => question.id);
  assert.equal(new Set(ids).size, ids.length);
  for (const question of GUIDED_QUESTIONS) {
    if (!question.when) continue;
    const source = GUIDED_QUESTIONS.find((other) => other.id === question.when?.question);
    assert.ok(source, `${question.id} depends on an unknown question`);
    for (const id of question.when.answers) assert.ok(source.answers?.some((answer) => answer.id === id), id);
  }
});

test("a family sees school questions and nobody else does", () => {
  const family = guidedQuestionsFor({ household: ["kids-primary"] }, "london").map((question) => question.id);
  const couple = guidedQuestionsFor({ household: ["solo"] }, "london").map((question) => question.id);
  assert.ok(family.includes("schools"));
  assert.ok(!couple.includes("schools"));
});

test("where you look decides the London-only questions, on the England site", () => {
  const ids = (answered: Record<string, string[]>) => guidedQuestionsFor(answered, "england").map((question) => question.id);
  const air = (answered: Record<string, string[]>) => guidedQuestionsFor(answered, "england")
    .flatMap((question) => question.answers ?? []).some((answer) => answer.id === "clean-air");
  assert.equal(ids({})[0], "where");
  assert.ok(ids({ where: ["london"] }).includes("street-trees"));
  assert.ok(air({ where: ["london"] }));
  assert.ok(!ids({ where: ["elsewhere"] }).includes("street-trees"));
  assert.ok(!air({ where: ["elsewhere"] }));
  assert.ok(!ids({}).includes("street-trees"));
});

test("a London-only site asks nothing about where, and always asks London's questions", () => {
  const ids = guidedQuestionsFor({}, "london").map((question) => question.id);
  assert.ok(!ids.includes("where"));
  assert.ok(ids.includes("street-trees"));
});

test("London keeps the search inside London, and you can see it and change it", () => {
  const london = guidedProfile(DEFAULT_PROFILE, { where: ["london"] }, { budget: null, bedrooms: null });
  assert.equal(london.zones?.length, 1);
  assert.equal(london.zones?.[0].label, "London");
  assert.equal(london.zones?.[0].kind, "polygon");
  assert.equal(london.where?.must, true);
  assertZones(london.zones);
  const elsewhere = guidedProfile(DEFAULT_PROFILE, { where: ["elsewhere"] }, { budget: null, bedrooms: null });
  assert.deepEqual(elsewhere.zones ?? [], []);
});

test("it stays short enough to finish", () => {
  assert.ok(guidedQuestionsFor({ household: ["kids-primary"] }, "london").length <= 13);
});

test("answers become an ordinary My match search", () => {
  const profile = guidedProfile(DEFAULT_PROFILE, {
    market: ["rent"], home: ["flat"], household: ["kids-primary"], schools: ["top-primary"], green: ["leafy"],
    "street-trees": ["trees"], park: ["park-must"], pace: ["quiet"], environment: ["flood"], nearby: ["shops"],
  }, { budget: 2400, bedrooms: 2 });
  const criteria = searchCriteria(profile);
  const ranges = criteria.flatMap((item) => (item.kind === "range" ? [item] : []));
  assert.equal(profile.market, "rent");
  assert.equal(profile.bedrooms, 2);
  assert.equal(profile.household, "kids-primary");
  assert.equal(ranges.find((item) => item.layer === "green-share")?.min, 50);
  assert.equal(ranges.find((item) => item.layer === "green-streets")?.min, 50);
  assert.equal(ranges.find((item) => item.layer === "flood-risk")?.max, 50);
  assert.equal(ranges.find((item) => item.layer === "supermarket-walk")?.max, 50);
  assert.ok(criteria.some((item) => item.kind === "custom" && item.criterion.id === "quiet-nights"));
  assert.equal(criteria.find((item) => item.kind === "place" && item.id === "park")?.must, true);
});

test("skipping everything leaves an empty search, and Doesn't matter asks for nothing", () => {
  assert.deepEqual(searchCriteria(guidedProfile(DEFAULT_PROFILE, {}, { budget: null, bedrooms: null })), []);
  const profile = guidedProfile(DEFAULT_PROFILE, { green: ["no-matter"], park: ["no-matter"] }, { budget: null, bedrooms: null });
  assert.deepEqual(searchCriteria(profile), []);
});

test("every answer at once still fits in a search", () => {
  const picks = Object.fromEntries(GUIDED_QUESTIONS.filter((question) => question.kind === "many")
    .map((question) => [question.id, (question.answers ?? []).filter((answer) => answer.id !== "no-matter").map((answer) => answer.id)]));
  const profile = guidedProfile(DEFAULT_PROFILE, { ...picks, green: ["leafy"], "street-trees": ["trees"], park: ["park-nice"],
    pace: ["quiet"], household: ["kids-primary"] }, { budget: null, bedrooms: null });
  const wanted = (question: string) => (GUIDED_QUESTIONS.find((item) => item.id === question)?.answers ?? []).length;
  assert.ok(wanted("nearby") > 0);
  assert.ok(searchCriteria(profile).length >= 15, `${searchCriteria(profile).length} criteria`);
});

test("each answer says what it asks of find_areas, the same criteria the site adds", () => {
  const answer = (question: string, id: string) => GUIDED_QUESTIONS.find((item) => item.id === question)?.answers?.find((item) => item.id === id);
  const find = (question: string, id: string) => agentArguments(answer(question, id)!);
  assert.deepEqual(find("where", "london"), { regions: ["london"] });
  assert.deepEqual(find("market", "rent"), { market: "rent" });
  assert.deepEqual(find("home", "flat"), { property_type: "flat" });
  const trees = find("street-trees", "trees").ranges?.[0];
  assert.equal(trees?.layer, "green-streets");
  assert.equal(trees?.min, 50);
  assert.deepEqual(find("park", "park-must").places, [{ label: "Park", category: "park", mode: "walk", max_minutes: 10, must: true }]);
  assert.deepEqual(find("schools", "top-primary").places,
    [{ label: "Top primary", top_school: 100, school_phase: "primary", mode: "walk", max_minutes: 10 }]);
  assert.deepEqual(find("pace", "lively").custom, [{ preset_id: "nightlife", direction: "higher" }]);
  assert.deepEqual(find("green", "no-matter"), {});
});

test("the API's questions are this list", () => {
  const file = new URL("../../api/area_api/guided_questions.json", import.meta.url);
  assert.equal(readFileSync(file, "utf8"), guidedQuestionsJson(), "stale: run npx tsx scripts/guided-questions-json.ts in web/");
});
