import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { BrandLockup } from "../src/components/brand-lockup";
import { fabricSize, KnitFabric, KnitLogo } from "../src/components/knit";
import { KnitIcon } from "../src/components/knit/knit-icon";
import { KnitOrnament } from "../src/components/knit/ornament";
import { SatinBar, SatinSteps } from "../src/components/knit/satin";
import { readAreaPageSeed, seedCache } from "../src/lib/area-page-seed";
import { ornamentGrid } from "../src/lib/ornaments";
import { PACKED_ROWS, packSeed, unpackSeed, type AreaSeedQuery } from "../src/lib/section-seed";

// The full-page budget (server HTML under 150 KB for /agents and /guide) is checked against a
// production build by scripts/page-weight.mjs in the full gate. These guard the pieces that once
// made those pages 1.4 MB: the hero's knitted band and the logo on every page's header.

test("a hero band reaches the server as an empty frame at the band's own proportions", () => {
  for (const kind of ["town", "fairisle", "selbu"] as const) {
    for (const cols of [104, 64]) {
      const html = renderToStaticMarkup(createElement(KnitOrnament, { kind, cols, className: "subpage-hero__ornament" }));
      assert.ok(!html.includes("<svg"), `${kind}/${cols}: no stitches in the server HTML`);
      assert.ok(html.length < 300, `${kind}/${cols}: ${html.length} bytes`);
      const { width, height } = fabricSize(ornamentGrid(kind, cols), 10, 9);
      assert.ok(html.includes(`aspect-ratio:${width} / ${height}`), `${kind}/${cols}: the frame keeps the band's size, so nothing shifts`);
    }
  }
});

test("the header's logo is a few flat shapes, not 52 KB of knitting on every page", () => {
  const html = renderToStaticMarkup(createElement(BrandLockup));
  assert.ok(html.length < 1_500, `lockup is ${html.length} bytes`);
  assert.match(renderToStaticMarkup(createElement(KnitLogo, {})), /role="img" aria-label="Close Knit"/);
  assert.match(renderToStaticMarkup(createElement(KnitLogo, { title: "" })), /aria-hidden="true"/);
});

test("a chart block is one rect, so a page of charts stays light", () => {
  const html = renderToStaticMarkup(createElement(SatinSteps, { count: 10, filled: 6, colour: "#2f5bd3" }));
  assert.equal(html.match(/<rect /g)?.length, 10);
  assert.doesNotMatch(html, /<path|clipPath/);
  const bar = renderToStaticMarkup(createElement(SatinBar, { value: 0.4, colour: "#2f5bd3" }));
  assert.ok(bar.length < 400, `a meter is ${bar.length} bytes`);
});

test("an icon is one stroked path", () => {
  const html = renderToStaticMarkup(createElement(KnitIcon, { name: "home" }));
  assert.equal(html.match(/<path /g)?.length, 1);
  assert.ok(html.length < 1_500, `icon is ${html.length} bytes`);
});

test("every public page type is weighed, live and on the demo build, under the 500 KB cap", async () => {
  const { CAP, HEADERS, PAGE_TYPES } = await import("../scripts/page-weight.mjs");
  assert.equal(CAP, 500_000);
  for (const type of ["home", "property", "school", "area-lsoa", "area-lad", "sector", "postcode", "about", "rankings"]) {
    assert.ok(type in PAGE_TYPES, type);
  }
  for (const [type, [demo, live, budget]] of Object.entries(PAGE_TYPES)) {
    assert.ok(budget <= CAP, `${type} budget ${budget}`);
    assert.match(live, /^\//, type);
    assert.ok(demo === null || demo.startsWith("/"), type);
  }
  assert.equal(HEADERS["X-Close-Knit-Team"], "1");
  assert.match(HEADERS["User-Agent"], /^ck-/);
});

test("fabric coordinates carry at most two decimals", () => {
  const html = renderToStaticMarkup(createElement(KnitFabric, { grid: ornamentGrid("town", 64) }));
  const coords = [...html.matchAll(/ (?:x|y|width|height)="([^"]+)"/g)].map((m) => m[1]);
  assert.ok(coords.length > 200);
  assert.deepEqual(coords.filter((v) => /\.\d{3,}/.test(v)), []);
});

test("knitting rendered from server pages is a client component, so the RSC payload does not repeat its SVG", () => {
  for (const file of ["brand-lockup.tsx", "knit/ornament.tsx", "knit/knit-icon.tsx"]) {
    const source = readFileSync(new URL(`../src/components/${file}`, import.meta.url), "utf8");
    assert.ok(source.startsWith('"use client";'), `${file} starts with "use client"`);
  }
});

// A home's page: the area sections it carries, with the home's own places and the overview layers.
const HOME: AreaSeedQuery = {
  geographyId: "uk:lsoa:E01000001", areaId: "uk:lsoa:E01000001", mode: "demo", release: "preview-2026-09", period: "2026-06",
  uprn: "100000000001", layers: true,
};

/** A production area's price timeline: 243 months, each with the same area, metric, source and meaning. */
function timeline(): Record<string, unknown>[] {
  return Array.from({ length: 243 }, (_, month) => ({
    geographyId: "uk:lsoa:E01000001", name: "City of London 001A", metricId: "price-per-square-metre",
    period: `${2006 + Math.floor((month + 5) / 12)}-${String(((month + 5) % 12) + 1).padStart(2, "0")}`,
    value: 5415.09 + month * 23.1, regionPercentile: 96, countryPercentile: 96 + (month % 4), direction: "higher-is-more",
    percentileMeaning: "96 = lower than 4% of London LSOAs", sampleCount: 37 - (month % 20), quality: month % 9 ? "observed" : "fallback",
    carrierGeographyId: null, carrierSampleCount: null, sourceVersion: "src-hmlr-pp-category-a-2026-08-england", carrier: "lsoa",
    londonPercentile: 96, englandPercentile: 96 + (month % 4),
  }));
}

test("a packed seed unpacks to exactly what the server read, lists shared by two bodies staying one object", () => {
  const prices = timeline();
  const seed = { "/a": { priceTimeline: prices, metricTimeline: prices, summary: { value: 1 } }, "/b": null, "/c": [1, 2, 3],
    "/d": { rows: [{ a: 1 }, { a: 2, b: 3 }, ...Array.from({ length: 8 }, (_, i) => ({ a: i }))] },
    "/e": { rows: [...Array.from({ length: 8 }, (_, i) => ({ a: i, c: [{ x: 1 }] })), { a: undefined }] } };
  prices[242] = { ...prices[242], carrier: "msoa", carrierName: "City of London · EC4Y" };
  const packed = packSeed(seed);
  const wire = JSON.parse(JSON.stringify(packed));
  assert.deepEqual(unpackSeed(wire), JSON.parse(JSON.stringify(seed)));
  const body = packed["/a"] as Record<string, unknown>;
  assert.equal(body.priceTimeline, body.metricTimeline, "one object for both");
  assert.ok(PACKED_ROWS in (body.priceTimeline as object));
  assert.ok(PACKED_ROWS in ((packed["/d"] as { rows: unknown }).rows as object), "an item may lack a key");
  assert.ok(!(PACKED_ROWS in ((packed["/e"] as { rows: unknown }).rows as object)), "an undefined value stays as it is");
  const unpacked = unpackSeed(packed)["/a"] as Record<string, unknown>;
  assert.equal(unpacked.priceTimeline, unpacked.metricTimeline);
  const size = (value: unknown) => JSON.stringify(value).length;
  assert.ok(size(packed["/a"]) < size({ priceTimeline: prices }) * 0.4, `${size(packed["/a"])} of ${size({ priceTimeline: prices })}`);
});

test("a home's page carries its area sections packed: the same data, within its weight budget", async (t) => {
  const saved = process.env.CLOSE_KNIT_API_URL;
  delete process.env.CLOSE_KNIT_API_URL;
  seedCache.clear();
  t.after(() => { if (saved !== undefined) process.env.CLOSE_KNIT_API_URL = saved; seedCache.clear(); });
  const seed = await readAreaPageSeed(HOME, new Headers());
  const packed = packSeed(seed);
  const [before, after] = [JSON.stringify(seed).length, JSON.stringify(packed).length];
  assert.deepEqual(unpackSeed(JSON.parse(JSON.stringify(packed))), JSON.parse(JSON.stringify(seed)));
  // The demo seed is 343 KB unpacked, 72 KB packed; the budget keeps it from growing back.
  assert.ok(after <= 100_000, `packed seed ${after} bytes (unpacked ${before})`);
  assert.ok(after < before * 0.35, `packed ${after} of ${before}`);
});

test("the seed is packed where pages hand it to the browser and unpacked before any hook reads it", () => {
  const provider = readFileSync(new URL("../src/components/section-seed.tsx", import.meta.url), "utf8");
  assert.match(provider, /unpackSeed\(seed\)/);
  for (const page of ["property/[uprn]/page.tsx", "area/[carrier]/[code]/page.tsx"]) {
    assert.match(readFileSync(new URL(`../src/app/${page}`, import.meta.url), "utf8"), /seed=\{packSeed\(seed\)\}/, page);
  }
});
