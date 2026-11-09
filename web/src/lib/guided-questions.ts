/**
 * The guided search's questions: one list for the site's wizard and for agents, so both ask the same things and an
 * answer means the same search. Answers only pick existing My match criteria, so the result is an ordinary list the
 * person can go on editing. tests/guided-questions.test.ts fails when an answer names something we cannot score.
 */
import type { Household, MatchCriterion, PreferenceProfile } from "./contracts";
import { CUSTOM_PRESETS } from "./custom-presets";
import { liveChips, lowerHalf, upperHalf } from "./match-ranges";
import { criterionId } from "./match-model";
import { addCriterion, freshSearch, setBudget, setMust } from "./match-search";

export type GuidedTopic = "basics" | "travel" | "family" | "green" | "calm" | "nearby";
export type GuidedKind = "one" | "many" | "budget" | "place";
/** What the site covers, or where a question has data. A question marked england is only for a site that covers more than London. */
export type GuidedCoverage = "england" | "london";

export interface GuidedAnswer {
  id: string;
  label: string;
  /** My match chips (lib/match-ranges.ts). */
  chips?: readonly string[];
  /** Layers ranked with a chip's default range: the better half, as chips do. */
  layers?: readonly string[];
  /** Ready-made comparisons (lib/custom-presets.ts). */
  presets?: readonly string[];
  /** A hard limit, not a preference. */
  must?: boolean;
  /** Keeps the search inside Greater London. */
  london?: boolean;
  coverage?: GuidedCoverage;
  household?: Household;
}

export interface GuidedQuestion {
  id: string;
  topic: GuidedTopic;
  kind: GuidedKind;
  text: string;
  hint?: string;
  answers?: readonly GuidedAnswer[];
  /** Asked only after one of these answers. */
  when?: { question: string; answers: readonly string[] };
  coverage?: GuidedCoverage;
}

const NO_MATTER = { id: "no-matter", label: "Doesn't matter" };
const FAMILY_ANSWERS = ["kids-under5", "kids-primary", "kids-secondary", "kids-mixed"];

export const GUIDED_QUESTIONS: readonly GuidedQuestion[] = [
  { id: "where", topic: "basics", kind: "one", text: "Where are you looking?", coverage: "england",
    answers: [{ id: "london", label: "London", london: true }, { id: "elsewhere", label: "Elsewhere in England" }] },
  { id: "market", topic: "basics", kind: "one", text: "Are you buying or renting?",
    answers: [{ id: "buy", label: "Buying" }, { id: "rent", label: "Renting" }] },
  { id: "budget", topic: "basics", kind: "budget", text: "What's your budget, and how many bedrooms?" },
  { id: "home", topic: "basics", kind: "one", text: "What kind of home?",
    answers: [{ id: "flat", label: "A flat" }, { id: "house", label: "A house" }, { id: "any", label: "Either" }] },
  { id: "trips", topic: "travel", kind: "place", text: "Where do you go most, and how long is too long?",
    hint: "Work, school, family. You can add more than one." },
  { id: "household", topic: "family", kind: "one", text: "Who's moving?",
    answers: [
      { id: "solo", label: "Me or a couple", household: "solo" },
      { id: "sharers", label: "Friends sharing", household: "sharers" },
      { id: "kids-under5", label: "Kids under 5", household: "kids-under5" },
      { id: "kids-primary", label: "Kids at primary", household: "kids-primary" },
      { id: "kids-secondary", label: "Kids at secondary", household: "kids-secondary" },
      { id: "kids-mixed", label: "Kids, mixed ages", household: "kids-mixed" },
      { id: "55plus", label: "55+ or downsizing", household: "55plus" },
    ] },
  { id: "schools", topic: "family", kind: "many", text: "What matters about schools?",
    hint: "Living nearby never guarantees a place.",
    when: { question: "household", answers: FAMILY_ANSWERS },
    answers: [{ id: "good-schools", label: "Good schools around", chips: ["good-schools"] },
      { id: "top-primary", label: "A top primary within a walk", chips: ["top-primary"] }, NO_MATTER] },
  { id: "green", topic: "green", kind: "one", text: "How green should it feel?",
    answers: [{ id: "leafy", label: "Leafy and green", layers: ["green-share"] },
      { id: "woodland", label: "Woods close by", layers: ["woodland-share"] }, NO_MATTER] },
  { id: "street-trees", topic: "green", kind: "one", text: "Trees along the street?", coverage: "london",
    answers: [{ id: "trees", label: "Yes, tree-lined streets", chips: ["street-trees"] }, NO_MATTER] },
  { id: "park", topic: "green", kind: "one", text: "How close should a park be?",
    answers: [{ id: "park-must", label: "Must be a short walk", chips: ["parks-nearby"], must: true },
      { id: "park-nice", label: "Nice to have", chips: ["parks-nearby"] }, NO_MATTER] },
  { id: "pace", topic: "calm", kind: "one", text: "Quiet or lively?",
    answers: [{ id: "quiet", label: "Quiet", chips: ["quiet-streets"], presets: ["quiet-nights"] },
      { id: "lively", label: "Lively, plenty going on", presets: ["nightlife"] }, NO_MATTER] },
  { id: "safety", topic: "calm", kind: "many", text: "What would help you feel safe?",
    answers: [{ id: "safer", label: "Less crime", chips: ["safer-streets"] },
      { id: "calmer", label: "Less antisocial behaviour", chips: ["less-disorder"] }, NO_MATTER] },
  { id: "environment", topic: "calm", kind: "many", text: "Anything to avoid?",
    answers: [{ id: "flood", label: "Flood risk", layers: ["flood-risk"] },
      { id: "clean-air", label: "Poor air", chips: ["clean-air"], coverage: "london" }, NO_MATTER] },
  { id: "nearby", topic: "nearby", kind: "many", text: "What do you want close by?",
    answers: [{ id: "station", label: "A station", chips: ["station-walk"] },
      { id: "cafes", label: "Cafés", chips: ["cafes-nearby"] }, { id: "gym", label: "A gym", chips: ["gym-nearby"] },
      { id: "shops", label: "A supermarket", layers: ["supermarket-walk"] },
      { id: "doctor", label: "A GP", layers: ["gp-walk"] }, { id: "culture", label: "Culture", presets: ["culture"] }] },
];

/**
 * The questions for these answers so far on a site with this coverage, in order: a condition unmet or no data leaves
 * one out. On the England site London's own questions wait for the person to say they are looking in London.
 */
export function guidedQuestionsFor(answered: Record<string, readonly string[]>, coverage: GuidedCoverage): GuidedQuestion[] {
  const inLondon = coverage === "london" || answered.where?.includes("london");
  const covered = (item: { coverage?: GuidedCoverage }) => (item.coverage === "london" ? inLondon
    : item.coverage !== "england" || coverage === "england");
  return GUIDED_QUESTIONS
    .filter((question) => covered(question)
      && (!question.when || question.when.answers.some((id) => answered[question.when!.question]?.includes(id))))
    .map((question) => ({ ...question, answers: question.answers?.filter(covered) }));
}

/** The layers the questions rank on where less is better; the others want the upper half. */
const LOWER_IS_BETTER = new Set(["flood-risk", "supermarket-walk", "gp-walk"]);

/** Greater London, roughly: a shape the person can see in My match's Where and change. */
const GREATER_LONDON: [number, number][] = [[51.69, -0.18], [51.68, 0.02], [51.62, 0.21], [51.56, 0.32], [51.47, 0.22],
  [51.4, 0.17], [51.31, 0.09], [51.29, -0.13], [51.33, -0.33], [51.4, -0.4], [51.46, -0.51], [51.55, -0.5], [51.62, -0.33]];

function answerCriteria(answer: GuidedAnswer): MatchCriterion[] {
  const chips = liveChips();
  return [
    ...(answer.london ? [{ kind: "where", must: true, zones: [{ kind: "polygon", points: GREATER_LONDON, label: "London" }] } as MatchCriterion] : []),
    ...(answer.chips ?? []).flatMap((id) => chips.filter((chip) => chip.id === id).map((chip) => chip.criterion)),
    ...(answer.layers ?? []).map((layer) => (LOWER_IS_BETTER.has(layer) ? lowerHalf(layer) : upperHalf(layer))),
    ...(answer.presets ?? []).flatMap((id) => CUSTOM_PRESETS.filter((preset) => preset.criterion.id === id)
      .map((preset): MatchCriterion => ({ kind: "custom", criterion: preset.criterion, direction: preset.direction }))),
  ];
}

/** What an answer adds to a find_areas call: the same criteria, in the tool's own words. */
export interface AgentArguments {
  regions?: string[];
  market?: string;
  property_type?: string;
  ranges?: Record<string, unknown>[];
  places?: Record<string, unknown>[];
  custom?: Record<string, unknown>[];
}

function compact(fields: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(fields).filter(([, value]) => value !== null && value !== undefined && value !== false));
}

export function agentArguments(answer: GuidedAnswer): AgentArguments {
  const out: AgentArguments = {};
  const must = answer.must ? true : undefined;
  if (answer.london) out.regions = ["london"];
  if (answer.id === "buy" || answer.id === "rent") out.market = answer.id;
  if (answer.id === "flat" || answer.id === "house" || answer.id === "any") out.property_type = answer.id;
  for (const criterion of answerCriteria(answer)) {
    if (criterion.kind === "range") {
      (out.ranges ??= []).push(compact({ layer: criterion.layer, scale: criterion.scale, min: criterion.min, max: criterion.max,
        soft_min: criterion.softMin, soft_max: criterion.softMax, must }));
    } else if (criterion.kind === "place") {
      const target = criterion.target;
      (out.places ??= []).push(compact({ label: criterion.label,
        ...(target.kind === "category" ? { category: target.category }
          : target.kind === "school" ? { top_school: target.top, school_phase: target.phase } : {}),
        mode: criterion.mode, max_minutes: criterion.targetMinutes, must }));
    } else if (criterion.kind === "custom") {
      (out.custom ??= []).push(compact({ preset_id: criterion.criterion.id, direction: criterion.direction, must }));
    }
  }
  return out;
}

/** The list for the API (api/area_api/guided_questions.json; tests/guided-questions.test.ts fails when it is stale). */
export function guidedQuestionsJson(): string {
  const rows = GUIDED_QUESTIONS.map(({ id, topic, kind, text, hint, when, coverage, answers }) => ({
    id, topic, kind, text, hint, when, coverage,
    answers: answers?.map((answer) => ({ id: answer.id, label: answer.label, coverage: answer.coverage, find: agentArguments(answer) })),
  }));
  return `${JSON.stringify(rows, null, 1)}\n`;
}

/** The search these answers ask for, in the questions' order: a new list, the person's marks and settings kept. */
export function guidedProfile(base: PreferenceProfile, answered: Record<string, readonly string[]>,
  money: { budget: number | null; bedrooms: number | null }): PreferenceProfile {
  const one = (question: string) => answered[question]?.[0];
  const market = one("market") === "rent" ? "rent" : one("market") === "buy" ? "buy" : undefined;
  const home = one("home");
  let profile = freshSearch(base);
  if (market) profile = setBudget(profile, { market });
  if (money.budget) profile = setBudget(profile, { target: money.budget });
  if (home === "flat" || home === "house" || home === "any") profile = setBudget(profile, { propertyType: home });
  if (money.bedrooms !== null) profile = { ...profile, bedrooms: money.bedrooms };
  for (const question of GUIDED_QUESTIONS) {
    for (const answer of question.answers ?? []) {
      if (!answered[question.id]?.includes(answer.id)) continue;
      if (answer.household) profile = { ...profile, household: answer.household };
      for (const criterion of answerCriteria(answer)) {
        profile = addCriterion(profile, criterion);
        if (answer.must) profile = setMust(profile, criterionId(criterion), true);
      }
    }
  }
  return profile;
}
