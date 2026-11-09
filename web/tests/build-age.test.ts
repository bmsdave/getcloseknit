import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { BUILD_AGE_LAYER, BUILD_ERAS, eraOfValue, isCategoricalLayer, readBuildAge } from "../src/lib/build-age";
import { METRIC_IDS } from "../src/lib/contracts";
import { METRICS } from "../src/lib/fixtures";
import { metricGuidePath } from "../src/lib/guide-routes";
import { HELP } from "../src/lib/help-texts";
import { effectiveScaleMode } from "../src/lib/legend-scale";
import { legendTitle, mapValueText } from "../src/lib/map-legend";
import { paintedMetric } from "../src/lib/map-metric-paint";
import { REAL_PUBLISHED_LAYERS } from "../src/lib/map-state";
import { findTopic } from "../src/lib/map-topics";
import { PALETTES } from "../src/lib/palettes";
import { rangeLayer } from "../src/lib/range-layers";
import { BATCH_PARTS } from "../src/lib/section-batch";

type Rgb = [number, number, number];
const rgb = (hex: string): Rgb => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)) as Rgb;
const luminance = (hex: string) => {
  const [r, g, b] = rgb(hex).map((v) => { const s = v / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const ratio = (a: string, b: string) => { const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };
const hue = (hex: string) => {
  const [r, g, b] = rgb(hex).map((v) => v / 255);
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
  if (d === 0) return 0;
  const h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return (h * 60 + 360) % 360;
};

const css = readFileSync(new URL("../src/app/globals.css", import.meta.url), "utf8");
const panel = (block: string) => block.match(/--panel-solid:\s*(#[0-9a-fA-F]{6})/)?.[1];
const DAY_PANEL = panel(css.match(/:root\s*{([^}]*)}/)?.[1] ?? "");
const NIGHT_PANEL = panel(css.match(/:root\[data-ui-theme="night"\]\s*{([^}]*)}/)?.[1] ?? "");

test("each era colour reads 3:1 on the Day and the Night panel", () => {
  assert.ok(DAY_PANEL && NIGHT_PANEL, "panel tokens must be found");
  for (const era of BUILD_ERAS) {
    assert.ok(ratio(era.colour, DAY_PANEL) >= 3, `${era.id} on Day ${ratio(era.colour, DAY_PANEL).toFixed(2)}`);
    assert.ok(ratio(era.colour, NIGHT_PANEL) >= 3, `${era.id} on Night ${ratio(era.colour, NIGHT_PANEL).toFixed(2)}`);
  }
});

test("no olive or pine green in the era ramp, and every colour differs", () => {
  for (const era of BUILD_ERAS) assert.ok(hue(era.colour) < 50 || hue(era.colour) > 185, `${era.id} hue ${hue(era.colour).toFixed(0)}`);
  assert.equal(new Set(BUILD_ERAS.map((era) => era.colour)).size, BUILD_ERAS.length);
});

test("the migration's legend is the ramp, value 1 = oldest", () => {
  const sql = readFileSync(new URL("../../deploy/migrations/139-build-age.sql", import.meta.url), "utf8");
  const legend = [...sql.matchAll(/\{"value": (\d), "colour": "(#[0-9a-f]{6})"/g)].map(([, value, colour]) => [Number(value), colour]);
  assert.deepEqual(legend, BUILD_ERAS.map((era, index) => [index + 1, era.colour]));
  const demo = METRICS.find((metric) => metric.id === BUILD_AGE_LAYER);
  assert.deepEqual(demo?.legend.map((stop) => stop.colour), BUILD_ERAS.map((era) => era.colour));
});

test("the layer is published, in Homes & area, with help, a guide and a section read", () => {
  assert.ok(METRIC_IDS.includes(BUILD_AGE_LAYER as (typeof METRIC_IDS)[number]));
  assert.ok(REAL_PUBLISHED_LAYERS.includes(BUILD_AGE_LAYER as (typeof REAL_PUBLISHED_LAYERS)[number]));
  assert.equal(findTopic(BUILD_AGE_LAYER)?.group, "homes-area");
  assert.ok(HELP[BUILD_AGE_LAYER as keyof typeof HELP].short.includes("before 1900"));
  assert.equal(metricGuidePath(BUILD_AGE_LAYER), "/guide/people-and-homes");
  assert.ok((BATCH_PARTS as readonly string[]).includes("build-age"));
});

test("an era is a class: own colours, no rank scale, no range criterion", () => {
  assert.ok(isCategoricalLayer(BUILD_AGE_LAYER));
  assert.equal(effectiveScaleMode(BUILD_AGE_LAYER, "percentile", false), "linear");
  assert.equal(rangeLayer(BUILD_AGE_LAYER), null);
  const base = METRICS.find((metric) => metric.id === BUILD_AGE_LAYER)!;
  for (const palette of PALETTES) assert.deepEqual(paintedMetric(base, palette, null).legend, base.legend);
});

test("values read as eras", () => {
  assert.equal(eraOfValue(1)?.id, "victorian");
  assert.equal(eraOfValue(6)?.id, "modern");
  assert.equal(eraOfValue(7), null);
  assert.equal(eraOfValue(null), null);
  assert.equal(mapValueText(3, { id: BUILD_AGE_LAYER, unit: "era" }), "Mostly Interwar (1919–1939)");
  assert.equal(legendTitle({ id: BUILD_AGE_LAYER, label: "Building age" }), "Building age · when most homes were built");
});

test("readBuildAge accepts only area-build-age.v1", () => {
  assert.equal(readBuildAge({ schemaVersion: "area-council-tax.v1", caveats: [] }), null);
  assert.ok(readBuildAge({ schemaVersion: "area-build-age.v1", caveats: [], value: null }));
});
