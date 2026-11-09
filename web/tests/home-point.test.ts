import assert from "node:assert/strict";
import test from "node:test";

import { POST } from "../src/app/api/v1/home-point/route";
import { findHomePoint, HOME_POINT_KEY, HOME_POINT_ROUTE, homePointFromLookup, parseHomePoint } from "../src/lib/home-point";

test("the stored home point: a postcode and [lon, lat], anything else dropped", () => {
  const stored = JSON.stringify({ schemaVersion: "home-point.v1", postcode: "N1 1AA", at: [-0.1, 51.54] });
  assert.deepEqual(parseHomePoint(stored), { postcode: "N1 1AA", at: [-0.1, 51.54] });
  assert.equal(parseHomePoint(null), null);
  assert.equal(parseHomePoint("not json"), null);
  assert.equal(parseHomePoint(JSON.stringify({ schemaVersion: "home-point.v1", postcode: "Islington", at: [-0.1, 51.54] })), null);
  assert.equal(parseHomePoint(JSON.stringify({ schemaVersion: "home-point.v1", postcode: "N1 1AA", at: [-0.1] })), null);
  assert.equal(parseHomePoint(JSON.stringify({ schemaVersion: "home-point.v0", postcode: "N1 1AA", at: [-0.1, 51.54] })), null);
  assert.match(HOME_POINT_KEY, /^close-knit\./);
});

test("a typed postcode becomes its centre via our own route, the postcode in a POST body; never a third party", async () => {
  const asked: { url: string; init?: RequestInit }[] = [];
  const fetchImpl = (async (url: string, init?: RequestInit) => {
    asked.push({ url, init });
    return new Response(JSON.stringify({ postcode: "N1 1AA", at: [-0.1, 51.54] }), { status: 200 });
  }) as unknown as typeof fetch;
  assert.deepEqual(await findHomePoint(" n1 1aa ", fetchImpl), { postcode: "N1 1AA", at: [-0.1, 51.54] });
  assert.equal(await findHomePoint("my house", fetchImpl), null);
  assert.equal(asked.length, 1);
  assert.equal(asked[0].url, HOME_POINT_ROUTE);
  assert.ok(asked[0].url.startsWith("/") && !asked[0].url.includes("n1"));
  assert.equal(asked[0].init?.method, "POST");
  assert.deepEqual(JSON.parse(String(asked[0].init?.body)), { postcode: "n1 1aa" });
  const missing = (async () => new Response("{}", { status: 404 })) as unknown as typeof fetch;
  assert.equal(await findHomePoint("ZZ1 1ZZ", missing), null);
  const junk = (async () => new Response(JSON.stringify({ postcode: "N1 1AA", at: "x" }), { status: 200 })) as unknown as typeof fetch;
  assert.equal(await findHomePoint("N1 1AA", junk), null);
});

test("the route: postcodes.io is asked server-side, the answer is { postcode, at }, nothing cached", async () => {
  const real = globalThis.fetch;
  const asked: string[] = [];
  globalThis.fetch = (async (url: string) => {
    asked.push(String(url));
    return new Response(JSON.stringify({ status: 200, result: { postcode: "N1 1AA", longitude: -0.1, latitude: 51.54, codes: {} } }), { status: 200 });
  }) as unknown as typeof fetch;
  try {
    const post = (body: unknown) => POST(new Request("http://localhost/api/v1/home-point", { method: "POST", body: JSON.stringify(body) }) as never);
    const found = await post({ postcode: "N1 1AA" });
    assert.equal(found.status, 200);
    assert.equal(found.headers.get("cache-control"), "no-store");
    assert.deepEqual(await found.json(), { postcode: "N1 1AA", at: [-0.1, 51.54] });
    assert.match(asked[0], /^https:\/\/api\.postcodes\.io\/postcodes\/N1%201AA$/);
    assert.equal((await post({ postcode: "my house" })).status, 400);
    assert.equal(asked.length, 1);
  } finally {
    globalThis.fetch = real;
  }
  assert.equal(homePointFromLookup(null), null);
  assert.equal(homePointFromLookup({ postcode: "N1 1AA", longitude: null, latitude: 51.5, areaName: null, districtName: null, area: null }), null);
});

test("/privacy's Clear forgets the home point with the map setup", async () => {
  const { clearDeviceData } = await import("../src/lib/device-data");
  const { MAP_DEVICE_KEYS } = await import("../src/lib/map-setup");
  const store = new Map<string, string>([[HOME_POINT_KEY, "{}"], ...MAP_DEVICE_KEYS.map((key): [string, string] => [key, "{}"])]);
  const previous = (globalThis as { window?: unknown }).window;
  (globalThis as { window?: unknown }).window = {
    localStorage: { getItem: (key: string) => store.get(key) ?? null, setItem: (key: string, value: string) => store.set(key, value), removeItem: (key: string) => store.delete(key) },
    dispatchEvent: () => true,
  };
  try {
    clearDeviceData();
  } finally {
    (globalThis as { window?: unknown }).window = previous;
  }
  assert.equal(store.size, 0);
});
