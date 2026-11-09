import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { METRIC_IDS } from "../src/lib/contracts";
import { METRICS } from "../src/lib/fixtures";
import { metricGuidePath } from "../src/lib/guide-routes";
import { HELP } from "../src/lib/help-texts";
import { legendTitle, mapValueText } from "../src/lib/map-legend";
import { REAL_PUBLISHED_LAYERS } from "../src/lib/map-state";
import { findTopic } from "../src/lib/map-topics";
import { metricPolarity } from "../src/lib/palettes";
import {
  barsCaption, barShares, demoPlanningTrends, HOME_WORKS_LAYER, type PlanningTrends, readPlanningTrends, REFUSAL_LAYER,
  RENOVATION_LAYER,
} from "../src/lib/planning-trends";
import { defaultScaleMode } from "../src/lib/map-setup";
import { scaleForTopic } from "../src/lib/map-topics";
import { CONTROL_LAYERS, controlLayers, controlSource, showsPlanningControls } from "../src/lib/map-planning-controls";
import { rangeLayer } from "../src/lib/range-layers";
import { BATCH_PARTS } from "../src/lib/section-batch";

const LAYERS = [HOME_WORKS_LAYER, REFUSAL_LAYER] as const;

test("the three layers are published, in Homes & area, with help, a guide, a range and a section read", () => {
  for (const layer of [...LAYERS, RENOVATION_LAYER]) {
    assert.ok(METRIC_IDS.includes(layer as (typeof METRIC_IDS)[number]), layer);
    assert.ok(REAL_PUBLISHED_LAYERS.includes(layer as (typeof REAL_PUBLISHED_LAYERS)[number]), layer);
    assert.equal(findTopic(layer)?.group, "homes-area");
    assert.ok(HELP[layer as keyof typeof HELP].short.includes("Open Government Licence"), layer);
    assert.equal(metricGuidePath(layer), "/guide/people-and-homes");
    assert.ok(rangeLayer(layer), `${layer} works as a range criterion`);
  }
  assert.ok((BATCH_PARTS as readonly string[]).includes("planning-trends"));
});

test("home works is neutral, refusals read as good when few", () => {
  assert.equal(metricPolarity(HOME_WORKS_LAYER), "neutral");
  assert.equal(metricPolarity(REFUSAL_LAYER), "good-low");
  assert.equal(metricPolarity(RENOVATION_LAYER), "good-high");
});

test("Refusals and Renovation open on Rank in view; Home works on its values", () => {
  // On England's fixed breaks nearly all of London read red (planning round 2).
  assert.equal(defaultScaleMode(REFUSAL_LAYER), "percentile");
  assert.equal(defaultScaleMode(RENOVATION_LAYER), "percentile");
  assert.equal(defaultScaleMode(HOME_WORKS_LAYER), "linear");
  assert.equal(scaleForTopic(findTopic(REFUSAL_LAYER)!, "linear"), "percentile");
  assert.equal(scaleForTopic(findTopic(HOME_WORKS_LAYER)!, "percentile"), "linear");
  assert.equal(rangeLayer(RENOVATION_LAYER)?.better, "higher");
});

test("conservation areas and Article 4 come with Renovation only, dashed and dotted in the theme's ink", () => {
  assert.equal(showsPlanningControls(RENOVATION_LAYER), true);
  assert.equal(showsPlanningControls(REFUSAL_LAYER), false);
  assert.match(controlSource("https://x.test").tiles?.[0] ?? "", /\/api\/v1\/tiles\/planning-controls\/\{z\}\/\{x\}\/\{y\}\.pbf/);
  const [fill, conservation, article4] = controlLayers("night");
  assert.deepEqual([fill.id, conservation.id, article4.id], [...CONTROL_LAYERS]);
  assert.equal(fill.paint?.["fill-opacity"], 0.06);
  assert.deepEqual(conservation.paint?.["line-dasharray"], [4, 2.5]);
  assert.equal(article4["source-layer"], "article4_areas");
  assert.equal(conservation.paint?.["line-color"], "#f4f7fa");
});

test("Renovation's demo legend uses migration 143's colours", () => {
  const sql = readFileSync(new URL("../../deploy/migrations/143-planning-renovation.sql", import.meta.url), "utf8");
  const legend = sql.slice(sql.indexOf("'legend', CASE"), sql.indexOf("'caveats'"));
  const colours = [...legend.matchAll(/'(#[0-9a-f]{6})'/g)].map(([, colour]) => colour);
  assert.equal(colours.length, 5);
  assert.deepEqual(METRICS.find((metric) => metric.id === RENOVATION_LAYER)?.legend.map((stop) => stop.colour), colours);
});

test("the demo legends use the migration's colours", () => {
  const sql = readFileSync(new URL("../../deploy/migrations/140-planning-trends.sql", import.meta.url), "utf8");
  for (const layer of LAYERS) {
    // The VALUES row of the layer, up to its last colour.
    const row = sql.match(new RegExp(`\\('${layer}', '[^']+', '[^']*', \\d,[\\s\\S]*?'#[0-9a-f]{6}'\\)`))?.[0] ?? "";
    const colours = [...row.matchAll(/'(#[0-9a-f]{6})'/g)].map(([, colour]) => colour);
    assert.equal(colours.length, 5, layer);
    assert.deepEqual(METRICS.find((metric) => metric.id === layer)?.legend.map((stop) => stop.colour), colours);
  }
});

test("values and titles read in words", () => {
  assert.equal(mapValueText(9.42, { id: HOME_WORKS_LAYER, unit: "per 1,000 homes a year" }), "9.4 home works a year per 1,000 homes");
  assert.equal(mapValueText(20.6, { id: REFUSAL_LAYER, unit: "%" }), "21% of home works refused");
  assert.equal(legendTitle({ id: REFUSAL_LAYER, label: "Refusals" }), "Refusals · share of home-works applications refused");
});

test("bars scale to the busiest year and keep a short year empty", () => {
  const years = [{ year: 2023, decided: 40, refused: 4, quarters: 4 }, { year: 2024, decided: null, refused: null, quarters: 4 },
    { year: 2025, decided: 20, refused: 2, quarters: 4 }];
  assert.deepEqual(barShares(years), [1, null, 0.5]);
  assert.deepEqual(barShares([{ year: 2025, decided: 0, refused: 0, quarters: 4 }]), [0]);
  const trends = { source: "datahub" } as PlanningTrends;
  assert.equal(barsCaption(trends), "Householder applications decided here, by year");
  assert.equal(barsCaption({ ...trends, source: "ps2" }), "Householder decisions in the council, by year");
});

test("readPlanningTrends accepts only area-planning-trends.v1", () => {
  assert.equal(readPlanningTrends({ schemaVersion: "area-build-age.v1", caveats: [] }), null);
  assert.ok(readPlanningTrends(demoPlanningTrends()));
  assert.equal(demoPlanningTrends().value, null);
});
