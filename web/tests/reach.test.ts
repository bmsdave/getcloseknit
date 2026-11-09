import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import type { Map as MapLibreMap } from "maplibre-gl";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { ReachPanel } from "../src/components/reach-panel";
import {
  blendReachRows, combinePins, combineReach, decodeReachBytes, reachFairest, reachMask, reachPinsHoverLines, reachPinsLegendLine, reachPinWeights, reachWalkMinutes, decodeReachRow, DEFAULT_REACH_BAND, DEFAULT_REACH_MINUTES, isReadyMeta, parseReachQuery, reachDelta,
  reachHoverLines, reachLegendLine, reachLine, reachQuery, reachRange, reachWithin, withReachQuery, type ReachMeta, type ReachRow,
} from "../src/lib/reach";
import {
  createReachPainter, REACH_MASK_LAYER, REACH_MASK_MIN_ZOOM, REACH_VEIL, REACH_VEIL_LOW, reachMaskLayer, resolveReachPin,
} from "../src/lib/map-reach-layer";
import { loadReachMeta, reachRowPath, fetchReachRow, resetReachData, ReachNotLoaded } from "../src/lib/reach-data";
import { parseReachQuery as parseMode, reachCredit, reachLine as lineOf, reachQuery as queryOf, reachRules } from "../src/lib/reach";
import { areaTileSourceId } from "../src/lib/area-tiles";
import { savedSetup } from "../src/lib/map-setup";

// The shared fixture (docs/reach-map.md §8): the minutes are invented, the ids are real. Rows are by origin.
interface FixtureRow { p10: number[]; p50: number[]; p90: number[] }
const fixture = JSON.parse(readFileSync(new URL("../../contracts/fixtures/reach.json", import.meta.url), "utf8")) as {
  order: string[]; orderHash: string; points: [number, number][]; nationalRailOnly: number[]; outsideLondon: string;
  version: Record<string, string>; rows: Record<string, Record<string, FixtureRow>>;
  exactPin: { at: [number, number]; band: string; neighbours: string[]; weights: number[]; cells: number[][] };
  multiPin: {
    pins: { lsoaId: string; mode: string; band: string; maxMinutes: number }[];
    meetsAll: boolean[]; binding: number[]; longest: (number | null)[]; longestPin: number[]; fairest: number[];
  };
};
const [CITY, CHINGFORD, LEA_BRIDGE, WALTHAMSTOW] = fixture.order;
const am = fixture.rows["weekday-am"];
const saturday = fixture.rows.saturday;
const bytes = (values: number[]) => Uint8Array.from(values);
const base64 = (values: number[]) => btoa(String.fromCharCode(...values));
const row = (id: string, values: FixtureRow, band = "weekday-am"): ReachRow => ({
  lsoaId: id, band, version: "v", orderHash: fixture.orderHash, p10: bytes(values.p10), p50: bytes(values.p50), p90: bytes(values.p90),
});
const list = (values: Uint8Array) => [...values];

const meta: ReachMeta = {
  schemaVersion: "reach-meta.v1", available: true, reason: null, withheld: [], networkReleaseId: "net", orderHash: fixture.orderHash,
  order: fixture.order, points: fixture.points, nationalRailOnly: fixture.nationalRailOnly, transitSource: "tfl", modes: null, unreachable: 255, capMinutes: 120,
  rangeMarginMinutes: 10, defaultBand: "weekday-am", attribution: "Powered by TfL Open Data", caveats: [],
  bands: [{ id: "weekday-am", label: "Weekday morning", departure: "Tuesday 08:00-09:00", confidence: "normal", status: "ready", version: "fixture00001", caveat: null }],
};

test("1, 2: a row's base64 decodes to the fixture's bytes", () => {
  assert.deepEqual(list(decodeReachBytes("AB8wJg==")), am[CITY].p50);
  assert.deepEqual(list(decodeReachBytes("IQAPdg==")), am[CHINGFORD].p50);
});

test("a served row decodes; a withheld or misshapen one is refused", () => {
  const body = {
    schemaVersion: "reach-row.v1", available: true, reason: null, withheld: [], lsoaId: CITY, band: "weekday-am", matrixVersion: "fixture00001",
    orderHash: fixture.orderHash, encoding: "base64-u8", length: 4,
    p10: base64(am[CITY].p10), p50: base64(am[CITY].p50), p90: base64(am[CITY].p90),
  };
  assert.deepEqual(list(decodeReachRow(body)!.p90), am[CITY].p90);
  assert.equal(decodeReachRow({ ...body, available: false, p50: null }), null);
  assert.equal(decodeReachRow({ ...body, length: 5 }), null);
});

test("3: one pin, 40 minutes: the areas within it", () => {
  assert.deepEqual(reachWithin(bytes(am[CITY].p50), 40), [0, 1, 3]);
});

test("4, 5: two pins take the slower of the two, so only areas within the limit for both count", () => {
  const combined = combineReach([bytes(am[CITY].p50), bytes(am[CHINGFORD].p50)], 4);
  assert.deepEqual(list(combined), [33, 31, 48, 118]);
  assert.deepEqual(reachWithin(combined, 40), [0, 1]);
  assert.deepEqual(reachWithin(combined, 50), [0, 1, 2]);
});

test("6: a move from 40 to 50 writes only the area that changed", () => {
  const combined = combineReach([bytes(am[CITY].p50), bytes(am[CHINGFORD].p50)], 4);
  assert.deepEqual(reachDelta(combined, 40, 50), { in: [2], out: [] });
  assert.deepEqual(reachDelta(combined, 50, 40), { in: [], out: [2] });
  assert.deepEqual(reachDelta(combined, 50, 50), { in: [], out: [] });
});

test("7: 255 wins, so an area out of reach of one pin is never in", () => {
  const combined = combineReach([bytes(am[CHINGFORD].p50), bytes(am[LEA_BRIDGE].p50)], 4);
  assert.deepEqual(list(combined), [50, 16, 15, 255]);
  assert.deepEqual(reachWithin(combined, 120), [0, 1, 2]);
});

test("a pin or band change compares with what the mask showed; with no pin nothing is veiled", () => {
  const before = combineReach([], 4);
  assert.deepEqual(reachWithin(before, 45), [0, 1, 2, 3]);
  const after = bytes(am[CITY].p50);
  assert.deepEqual(reachDelta(after, 45, 45, before), { in: [], out: [2] });
  assert.deepEqual(reachDelta(after, 0, 45, null), { in: [0, 1, 3], out: [] });
});

test("8, 9: the range widens the spread by the margin and a 255 high end reads the cap", () => {
  assert.deepEqual(reachRange(am[CITY].p10[1], am[CITY].p90[1], 10, 120), [18, 46]);
  assert.deepEqual(reachRange(am[CHINGFORD].p10[3], am[CHINGFORD].p90[3], 10, 120), [80, 120]);
  assert.deepEqual(reachRange(4, 6, 10, 120), [0, 16]);
});

test("hover: minutes and range, Over 2 hours or no trip found in a normal band, No trip found in a weak one", () => {
  const city = row(CITY, am[CITY]);
  assert.equal(reachLine(city, 1, false, meta), "31 min, range 18-46");
  assert.equal(reachLine(row(WALTHAMSTOW, am[WALTHAMSTOW]), 2, false, meta), "Over 2 hours or no trip found");
  assert.equal(reachLine(row(WALTHAMSTOW, saturday[WALTHAMSTOW], "saturday"), 2, true, meta), "No trip found");
});

test("panel: a normal band still shows the model caveats the API sends", () => {
  const caveat = "Minutes run between neighbourhood centres. The Overground and Elizabeth line are a frequency approximation.";
  const ready = { ...meta, caveats: [caveat] } as Parameters<typeof ReachPanel>[0]["meta"];
  const html = renderToStaticMarkup(createElement(ReachPanel, {
    map: {} as MapLibreMap, meta: ready, start: { pins: [], band: "weekday-am", minutes: 45, mode: "transit", settings: [], view: "all" }, selected: null, zoom: 12, collapsed: false, onToggle: () => {}, onAddress: () => {}, onReloadMeta: () => {},
  }));
  assert.match(html, /data-testid="reach-model-caveat"/);
  assert.ok(html.includes(caveat));
  assert.doesNotMatch(html, /data-testid="reach-caveat"/);
});

test("hover: two pins show one line each; a National Rail-only area says so; outside the matrix nothing", () => {
  const rows = [row(CITY, am[CITY]), row(CHINGFORD, am[CHINGFORD])];
  assert.deepEqual(reachHoverLines(CITY, rows, false, meta), ["Pin 1: 0 min, range 0-10", "Pin 2: 33 min, range 19-48", "Between area centres, not door to door"]);
  assert.deepEqual(reachHoverLines(LEA_BRIDGE, rows.slice(0, 1), false, meta),
    ["48 min, range 31-65", "National Rail not modelled: may be quicker", "Between area centres, not door to door"]);
  assert.deepEqual(reachHoverLines(fixture.outsideLondon, rows, false, meta), []);
  assert.deepEqual(reachHoverLines(CITY, [], false, meta), []);
});

test("the legend line names the limit and the pins", () => {
  assert.equal(reachLegendLine(45, 2), "Within 45 min of both pins");
  assert.equal(reachLegendLine(30, 1), "Within 30 min of the pin");
  assert.equal(reachLegendLine(45, 0), "Tap the map to drop a pin");
});

test("flag off or not loaded: the page draws nothing", () => {
  assert.equal(isReadyMeta(meta), true);
  assert.equal(isReadyMeta({ ...meta, available: false, reason: "withheld", withheld: ["reachMap"], order: null, points: null, bands: null }), false);
  assert.equal(isReadyMeta({ ...meta, available: false, reason: "not-loaded", order: null, points: null, bands: null }), false);
});

test("the address holds codes, band and minutes, and defaults are left out", () => {
  const pins = [{ lsoaId: CITY, at: [-0.123456, 51.654321] as [number, number] }, { lsoaId: CHINGFORD, at: null }];
  const query = reachQuery({ pins, band: "saturday", minutes: 60 });
  const parameters = new URLSearchParams(query);
  assert.equal(parameters.get("reach"), "E01000001,E01004394");
  assert.equal(parameters.get("reachBand"), "saturday");
  assert.equal(parameters.get("reachMinutes"), "60");
  assert.equal(new URLSearchParams(reachQuery({ pins, band: DEFAULT_REACH_BAND, minutes: DEFAULT_REACH_MINUTES })).has("reachBand"), false);
  assert.equal(new URLSearchParams(reachQuery({ pins, band: DEFAULT_REACH_BAND, minutes: DEFAULT_REACH_MINUTES })).has("reachMinutes"), false);
  assert.equal(reachQuery({ pins: [], band: "saturday", minutes: 60 }), "");
  // The tap's coordinates never reach the address.
  assert.doesNotMatch(query, /0\.123|51\.654/);
  const each = { band: "saturday", minutes: 60, mode: "transit" };
  assert.deepEqual(parseReachQuery(query), { pins: [CITY, CHINGFORD], ...each, settings: [each, each], view: "all" });
});

test("an address's invalid values are dropped silently", () => {
  assert.deepEqual(parseReachQuery("reach=nope,E01000001,E01000001,E01004394,E01004427&reachBand=sunday&reachMinutes=47"),
    { pins: [CITY, CHINGFORD, LEA_BRIDGE], band: DEFAULT_REACH_BAND, minutes: DEFAULT_REACH_MINUTES, mode: "transit",
      settings: [0, 1, 2].map(() => ({ band: DEFAULT_REACH_BAND, minutes: DEFAULT_REACH_MINUTES, mode: "transit" })), view: "all" });
  assert.equal(parseReachQuery("reach=E01000001&reachMinutes=125").minutes, DEFAULT_REACH_MINUTES);
  assert.equal(parseReachQuery("reach=E01000001&reachMinutes=0").minutes, DEFAULT_REACH_MINUTES);
  assert.deepEqual(parseReachQuery("").pins, []);
});

test("withReachQuery keeps the map's own params and replaces reach's", () => {
  const query = withReachQuery("layer=crime&reach=E01000001&reachMinutes=60", "reach=E01004394");
  assert.deepEqual(Object.fromEntries(new URLSearchParams(query)), { layer: "crime", reach: "E01004394" });
  assert.equal(withReachQuery("layer=crime&reach=E01000001&reachBand=saturday", ""), "layer=crime");
});

test("reach travels in the address only, never in the setup saved on this device", () => {
  assert.equal(savedSetup("layer=crime&reach=E01000001&reachBand=saturday&reachMinutes=60"), "layer=crime");
});

test("the mask is one fill on LSOA tiles: clear in reach, lighter for National Rail-only, veiled by default", () => {
  const layer = reachMaskLayer(areaTileSourceId("lsoa"), "day");
  assert.equal(layer.id, REACH_MASK_LAYER);
  assert.equal(layer["source-layer"], "lsoa");
  assert.equal(layer.minzoom, REACH_MASK_MIN_ZOOM);
  assert.equal(layer.paint?.["fill-color"], "#d1d5d3");
  assert.deepEqual(layer.paint?.["fill-opacity"], ["case",
    ["boolean", ["feature-state", "reachIn"], false], 0,
    ["boolean", ["feature-state", "reachLow"], false], REACH_VEIL_LOW,
    REACH_VEIL]);
});

function painter() {
  const writes: { id: string; state: Record<string, unknown> }[] = [];
  const frames: (() => void)[] = [];
  const paint = createReachPainter(fixture.order, (id, state) => writes.push({ id, state }), {
    request: (callback) => frames.push(callback), cancel: () => { frames.length = 0; },
  });
  return { writes, frames, paint, run: () => frames.splice(0).forEach((frame) => frame()) };
}

test("the slider writes only what changed, at most once a frame, and sends nothing", () => {
  const { writes, frames, paint, run } = painter();
  const fetched: string[] = [];
  const realFetch = globalThis.fetch;
  globalThis.fetch = (async (url: string) => { fetched.push(url); return new Response("{}"); }) as typeof fetch;
  try {
    const combined = combineReach([bytes(am[CITY].p50), bytes(am[CHINGFORD].p50)], 4);
    paint.show(combined, 40);
    run();
    assert.deepEqual(writes.map((write) => write.id), [CITY, CHINGFORD]);
    writes.length = 0;
    // 50 moves between two frames: one frame, one write.
    for (let move = 0; move < 50; move += 1) paint.show(combined, move % 2 ? 40 : 50);
    paint.show(combined, 50);
    assert.equal(frames.length, 1);
    run();
    assert.deepEqual(writes, [{ id: LEA_BRIDGE, state: { reachIn: true } }]);
    assert.deepEqual(fetched, []);
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("reachLow is written once per meta load; clearing empties every area's state; a style reload writes again", () => {
  const { writes, paint, run } = painter();
  paint.markLow([2]);
  assert.deepEqual(writes, [{ id: LEA_BRIDGE, state: { reachLow: true } }]);
  writes.length = 0;
  paint.show(bytes(am[CITY].p50), 40);
  run();
  writes.length = 0;
  paint.rewrite();
  run();
  assert.deepEqual(writes.map((write) => write.state), [{ reachLow: true }, { reachIn: true }, { reachIn: true }, { reachIn: true }]);
  writes.length = 0;
  paint.clear();
  assert.equal(writes.length, 4);
  assert.deepEqual(writes[0].state, { reachIn: false, reachLow: false });
});

function pinMap(answers: ({ id?: number; sourceLayer: string; source: string } | undefined)[], zoom = 12) {
  const asked: unknown[] = [];
  return {
    asked,
    map: {
      getZoom: () => zoom,
      project: ([x, y]: [number, number]): [number, number] => [x, y],
      queryRenderedFeatures: (_point: unknown, options: unknown) => { asked.push(options); const answer = answers.shift(); return answer ? [answer] : []; },
      once: (_event: string, listener: () => void) => { listener(); },
      triggerRepaint: () => undefined,
    },
  };
}
const tile = (code: number) => ({ id: code, source: areaTileSourceId("lsoa"), sourceLayer: "lsoa" });
const order = new Set(fixture.order);
const inLondon: [number, number] = [-0.1, 51.5];
const bognor: [number, number] = [-0.68, 50.78];

test("a tap becomes the LSOA under it, from the mask alone", async () => {
  const { map, asked } = pinMap([tile(1000001)]);
  assert.deepEqual(await resolveReachPin(map, inLondon, order), { kind: "pin", id: CITY });
  assert.deepEqual(asked, [{ layers: [REACH_MASK_LAYER] }]);
});

test("tiles still loading: it waits for idle and asks once more", async () => {
  assert.deepEqual(await resolveReachPin(pinMap([undefined, tile(1004394)]).map, inLondon, order), { kind: "pin", id: CHINGFORD });
  assert.deepEqual(await resolveReachPin(pinMap([undefined, undefined]).map, inLondon, order), { kind: "again" });
});

test("12: a pin outside London is refused, naming its area for England's matrix, and below the mask's zoom it asks to zoom in", async () => {
  assert.deepEqual(await resolveReachPin(pinMap([tile(1031453)]).map, bognor, order), { kind: "outside", id: "uk:lsoa:E01031453" });
  assert.deepEqual(await resolveReachPin(pinMap([undefined, undefined]).map, bognor, order), { kind: "outside" });
  assert.deepEqual(await resolveReachPin(pinMap([tile(1000001)], 7).map, inLondon, order), { kind: "zoom" });
});

test("a row request names the LSOA, the band and the version, and is held in memory", async () => {
  resetReachData();
  const urls: string[] = [];
  const answer = {
    schemaVersion: "reach-row.v1", available: true, reason: null, withheld: [], lsoaId: CITY, band: "saturday", matrixVersion: "fixture00002",
    orderHash: fixture.orderHash, encoding: "base64-u8", length: 4,
    p10: base64(saturday[CITY].p10), p50: base64(saturday[CITY].p50), p90: base64(saturday[CITY].p90),
  };
  const fetcher = (async (url: string) => { urls.push(url); return Response.json(answer); }) as unknown as typeof fetch;
  const first = await fetchReachRow(CITY, "saturday", "fixture00002", fetcher);
  const again = await fetchReachRow(CITY, "saturday", "fixture00002", fetcher);
  assert.equal(first, again);
  assert.deepEqual(urls, ["/api/v1/reach/rows/uk%3Alsoa%3AE01000001?band=saturday&v=fixture00002"]);
  assert.equal(reachRowPath(CITY, "saturday", "fixture00002"), urls[0]);
});

test("a row that cannot be read is an error and is not kept", async () => {
  resetReachData();
  let calls = 0;
  const fetcher = (async () => { calls += 1; return new Response("nope", { status: 500 }); }) as unknown as typeof fetch;
  await assert.rejects(fetchReachRow(CITY, "weekday-am", "x", fetcher));
  await assert.rejects(fetchReachRow(CITY, "weekday-am", "x", fetcher));
  assert.equal(calls, 2);
});

test("meta is fetched once, and once more only when asked afresh", async () => {
  resetReachData();
  let calls = 0;
  const fetcher = (async () => { calls += 1; return Response.json(meta); }) as unknown as typeof fetch;
  assert.equal((await loadReachMeta({ fetcher })).orderHash, fixture.orderHash);
  await loadReachMeta({ fetcher });
  assert.equal(calls, 1);
  await loadReachMeta({ fresh: true, fetcher });
  assert.equal(calls, 2);
});

test("a band one map holds only inside London is not loaded for a pin outside it, not a failure (§15)", async () => {
  resetReachData();
  const fetcher = (async () => Response.json({ schemaVersion: "reach-row.v1", available: false, reason: "not-loaded", withheld: [],
    lsoaId: CITY, mode: "transit", band: "saturday", coverage: "england" })) as unknown as typeof fetch;
  await assert.rejects(fetchReachRow(CITY, "saturday", "v1", fetcher, "transit", "england"), ReachNotLoaded);
});

test("meta skips the browser's cache: a withheld answer kept before the owner's preview link never hides Reach", async () => {
  resetReachData();
  const caches: (RequestCache | undefined)[] = [];
  const fetcher = (async (_url: string, init?: RequestInit) => { caches.push(init?.cache); return Response.json(meta); }) as unknown as typeof fetch;
  await loadReachMeta({ fetcher });
  await loadReachMeta({ fetcher, coverage: "england" });
  assert.deepEqual(caches, ["no-cache", "no-cache"]);
});

test("England's meta and rows (§14) name their coverage and are held apart from London's", async () => {
  resetReachData();
  const urls: string[] = [];
  const fetcher = (async (url: string) => { urls.push(url); return Response.json(meta); }) as unknown as typeof fetch;
  await loadReachMeta({ fetcher });
  await loadReachMeta({ fetcher, coverage: "england" });
  await loadReachMeta({ fetcher, coverage: "england" });
  assert.deepEqual(urls, ["/api/v1/reach/meta", "/api/v1/reach/meta?coverage=england"]);
  assert.equal(reachRowPath(CITY, "weekday-am", "v1", "walk", "england"),
    `/api/v1/reach/rows/${encodeURIComponent(CITY)}?band=weekday-am&mode=walk&coverage=england&v=v1`);
  assert.equal(reachRowPath(CITY, "weekday-am", "v1"), `/api/v1/reach/rows/${encodeURIComponent(CITY)}?band=weekday-am&v=v1`);
});

// ---- Ways of travelling (docs/reach-map.md section 11) ----

test("a mode other than transit goes in the address and the row's path", () => {
  assert.equal(parseMode("reach=E01000001&reachMode=walk").mode, "walk");
  assert.equal(parseMode("reach=E01000001&reachMode=hover").mode, "transit");
  assert.equal(parseMode("reach=E01000001").mode, "transit");
  assert.match(queryOf({ pins: [{ lsoaId: CITY }], band: "weekday-am", minutes: 45, mode: "car" }), /reachMode=car/);
  assert.doesNotMatch(queryOf({ pins: [{ lsoaId: CITY }], band: "weekday-am", minutes: 45, mode: "transit" }), /reachMode/);
  assert.match(reachRowPath(CITY, "weekday-am", "v1", "walk"), /&mode=walk&/);
  assert.doesNotMatch(reachRowPath(CITY, "weekday-am", "v1"), /mode=/);
});

test("the same version and band of two modes are two rows", async () => {
  resetReachData();
  const urls: string[] = [];
  const body = { schemaVersion: "reach-row.v1", available: true, lsoaId: CITY, band: "weekday-am", matrixVersion: "v1",
    orderHash: "h", encoding: "base64-u8", length: 1, p10: "AQ==", p50: "AQ==", p90: "AQ==" };
  const fetcher = (async (url: string) => { urls.push(url); return new Response(JSON.stringify(body)); }) as unknown as typeof fetch;
  await fetchReachRow(CITY, "weekday-am", "v1", fetcher, "walk");
  await fetchReachRow(CITY, "weekday-am", "v1", fetcher, "cycle");
  assert.equal(urls.length, 2);
  resetReachData();
});

test("a street mode reads one time, with no spread and no rail note", () => {
  const meta = { rangeMarginMinutes: 10, nationalRailOnly: [0], capMinutes: 120 } as never;
  const rules = reachRules(meta, "walk") as { rangeMarginMinutes: number; capMinutes: number; nationalRailOnly: number[] };
  assert.deepEqual(rules.nationalRailOnly, []);
  const row = { p10: [31], p50: [31], p90: [31] } as never;
  assert.equal(lineOf(row, 0, false, rules), "31 min");
  assert.equal(reachRules(meta, "transit"), meta);
});

test("the credit names National Rail's absence only while it is absent", () => {
  assert.equal(reachCredit({ attribution: "TfL", transitSource: "tfl" }), "TfL · National Rail not modelled");
  assert.equal(reachCredit({ attribution: "TfL · National Rail timetables", transitSource: "all" }), "TfL · National Rail timetables");
});

// ---- §12: exact pins and several pins, the same fixture cases as api/tests/test_reach_pins.py ----

const BLEND = { neighbours: 4, power: 2, floorKm: 0.05, minShare: 0.5, walkMetresPerMinute: 80, detour: 1.3, floorMetresPerMinute: { walk: 100, cycle: 500, car: 1900, transit: 3300 }, paceMinKm: 0.5, paceModes: ["walk", "cycle", "car"] };

test("exact pin: the nearest centres, their weights and the blended minutes match the tools", () => {
  const { at, neighbours, weights, cells, band } = fixture.exactPin;
  const picked = reachPinWeights(fixture.points, at, BLEND);
  assert.deepEqual(picked.map((entry) => fixture.order[entry.index]), neighbours);
  assert.deepEqual(picked.map((entry) => Math.round(entry.weight * 10000) / 10000), weights);
  const rows = picked.map((entry) => row(fixture.order[entry.index], fixture.rows[band][fixture.order[entry.index]], band));
  const walks = fixture.points.map((point) => reachWalkMinutes(at, point, BLEND));
  const blended = blendReachRows(rows, picked.map((entry) => entry.weight), walks, BLEND, CHINGFORD);
  assert.deepEqual(fixture.order.map((_, origin) => [blended.p10[origin], blended.p50[origin], blended.p90[origin]]), cells);
});

test("exact pin: a tap on a centre reads that centre's row", () => {
  const picked = reachPinWeights(fixture.points, fixture.points[0], BLEND);
  const rows = picked.map((entry) => row(fixture.order[entry.index], am[fixture.order[entry.index]]));
  assert.deepEqual(list(blendReachRows(rows, picked.map((entry) => entry.weight), null, BLEND, CITY).p50), am[CITY].p50);
});

test("exact pin: never faster than the way allows, and no trip stays 255 (as reach.blend_cells)", () => {
  const one = (p10: number, p50: number, p90: number) => ({ ...row(CITY, { p10: [p10], p50: [p50], p90: [p90] }), p10: Uint8Array.of(p10), p50: Uint8Array.of(p50), p90: Uint8Array.of(p90) });
  const far = blendReachRows([one(10, 12, 14), one(10, 12, 14)], [0.6, 0.4], [73], BLEND, CITY, "walk");
  assert.deepEqual([far.p10[0], far.p50[0], far.p90[0]], [45, 45, 45]);
  const none = blendReachRows([one(255, 255, 255)], [1], [130], BLEND, CITY);
  assert.deepEqual([none.p10[0], none.p50[0], none.p90[0]], [255, 255, 255]);
});

test("exact pin: a street pin takes its neighbours' pace over the origin's line (as reach.blend_cells)", () => {
  const one = (p10: number, p50: number, p90: number) => ({ ...row(CITY, { p10: [p10], p50: [p50], p90: [p90] }), p10: Uint8Array.of(p10), p50: Uint8Array.of(p50), p90: Uint8Array.of(p90) });
  const cell = (found: ReturnType<typeof blendReachRows>) => [found.p10[0], found.p50[0], found.p90[0]];
  const river = [one(80, 80, 80), one(100, 100, 100)];
  assert.deepEqual(cell(blendReachRows(river, [0.5, 0.5], [40], BLEND, CITY, "walk", [[40], [50]])), [80, 80, 80]);
  assert.deepEqual(cell(blendReachRows(river, [0.5, 0.5], [40], BLEND, CITY, "transit", [[40], [50]])), [40, 40, 40]);
  const own = [one(0, 0, 0), one(72, 72, 72), one(34, 34, 34)];
  assert.deepEqual(cell(blendReachRows(own, [0.6, 0.25, 0.15], [54], BLEND, CITY, "walk", [[0], [60], [30]])), [63, 63, 63]);
  const near = [one(3, 4, 255), one(5, 6, 7)];
  assert.deepEqual(cell(blendReachRows(near, [0.5, 0.5], [3], BLEND, CITY, "cycle", [[2], [4]])), [4, 5, 255]);
});

test("several pins: each pin's own limit, the binding pin and the fairest areas match find_areas", () => {
  const { pins, meetsAll, binding, longest, longestPin, fairest } = fixture.multiPin;
  const areas = combinePins(pins.map((pin) => bytes(fixture.rows[pin.band][pin.lsoaId].p50)), pins.map((pin) => pin.maxMinutes));
  assert.deepEqual(areas.map((area) => area.meetsAll), meetsAll);
  assert.deepEqual(areas.map((area) => area.binding), binding);
  assert.deepEqual(areas.map((area) => area.longest), longest);
  assert.deepEqual(areas.map((area) => area.longestPin), longestPin);
  assert.deepEqual(reachFairest(areas), fairest);
  assert.deepEqual(list(reachMask(areas, "all")), meetsAll.map((meets) => (meets ? 0 : 255)));
  assert.deepEqual(list(reachMask(areas, "fairest")), fixture.order.map((_, index) => (fairest.includes(index) ? 0 : 255)));
});

test("several pins: the legend and the hover say which pin sets the limit", () => {
  const { pins } = fixture.multiPin;
  const areas = combinePins(pins.map((pin) => bytes(fixture.rows[pin.band][pin.lsoaId].p50)), pins.map((pin) => pin.maxMinutes));
  assert.equal(reachPinsLegendLine([{ minutes: 60 }, { minutes: 30 }], "all", 2), "Within each pin's own limit");
  assert.equal(reachPinsLegendLine([{ minutes: 45 }, { minutes: 45 }], "all", 2), "Within 45 min of both pins");
  assert.equal(reachPinsLegendLine([{ minutes: 45 }, { minutes: 45 }, { minutes: 45 }], "all", 2), "Within 45 min of all 3 pins");
  assert.equal(reachPinsLegendLine([{ minutes: 60 }, { minutes: 30 }], "fairest", 1), "Fairest for all 2 pins: longest trip within 10 min of the best");
  assert.equal(reachPinsLegendLine([{ minutes: 5 }, { minutes: 5 }], "all", 0), "No area is within every pin's limit");
  const hover = pins.map((pin) => ({ row: row(pin.lsoaId, fixture.rows[pin.band][pin.lsoaId], pin.band), weak: pin.band === "saturday", rules: meta }));
  assert.deepEqual(reachPinsHoverLines(LEA_BRIDGE, hover, areas, "all", fixture.order, false), [
    "Pin 1: 48 min, range 31-65", "Pin 2: 22 min, range 8-37", "Pin 2 sets the limit: 8 min to spare",
    "National Rail not modelled: may be quicker", "Between area centres, not door to door"]);
  assert.deepEqual(reachPinsHoverLines(WALTHAMSTOW, hover, areas, "all", fixture.order, true).slice(2), [
    "Pin 2 sets the limit: no trip found", "From area centres to the pin"]);
  assert.equal(reachPinsHoverLines(CITY, hover, areas, "fairest", fixture.order, false)[2], "Longest trip: Pin 2, 42 min");
});

test("the address holds each pin's own band, limit and way, and older links still open", () => {
  const pins = [{ lsoaId: CITY, at: null, band: "weekday-am" as const, minutes: 60, mode: "transit" as const },
    { lsoaId: CHINGFORD, at: [-0.1, 51.5] as [number, number], band: "saturday" as const, minutes: 30, mode: "walk" as const }];
  const query = reachQuery({ pins, band: DEFAULT_REACH_BAND, minutes: DEFAULT_REACH_MINUTES, view: "fairest" });
  const parameters = new URLSearchParams(query);
  assert.equal(parameters.get("reachBand"), "weekday-am,saturday");
  assert.equal(parameters.get("reachMinutes"), "60,30");
  assert.equal(parameters.get("reachMode"), "transit,walk");
  assert.equal(parameters.get("reachView"), "fairest");
  assert.doesNotMatch(query, /51\.5|0\.1/);
  const parsed = parseReachQuery(query);
  assert.deepEqual(parsed.settings, [{ band: "weekday-am", minutes: 60, mode: "transit" }, { band: "saturday", minutes: 30, mode: "walk" }]);
  assert.equal(parsed.view, "fairest");
  // One pin never writes the view; an old link's single values are every pin's.
  assert.equal(new URLSearchParams(reachQuery({ pins: pins.slice(0, 1), band: DEFAULT_REACH_BAND, minutes: 45, view: "fairest" })).has("reachView"), false);
  assert.deepEqual(parseReachQuery("reach=E01000001,E01004394&reachMinutes=30").settings.map((entry) => entry.minutes), [30, 30]);
});
