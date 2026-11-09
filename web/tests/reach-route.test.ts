import assert from "node:assert/strict";
import test from "node:test";

import { NextRequest } from "next/server";

import { GET as getMeta } from "../src/app/api/v1/reach/meta/route";
import { GET as getRow } from "../src/app/api/v1/reach/rows/[lsoaId]/route";

const ENV_KEY = "CLOSE_KNIT_API_URL";
const previousEnv = process.env[ENV_KEY];
const previousFetch = globalThis.fetch;
const CACHE = "public, max-age=31536000, immutable";

function fakeApi(): string[] {
  const urls: string[] = [];
  globalThis.fetch = (async (url: string) => {
    urls.push(String(url));
    return new Response(JSON.stringify({ available: true }), { headers: { "content-type": "application/json", "cache-control": CACHE } });
  }) as typeof fetch;
  return urls;
}

test.afterEach(() => {
  if (previousEnv === undefined) delete process.env[ENV_KEY];
  else process.env[ENV_KEY] = previousEnv;
  globalThis.fetch = previousFetch;
});

test("the site passes reach meta and rows to the API, band, version and cache header kept", async () => {
  process.env[ENV_KEY] = "http://api.test";
  const urls = fakeApi();
  assert.equal((await getMeta(new NextRequest("http://web.test/api/v1/reach/meta"))).status, 200);
  const row = await getRow(new NextRequest("http://web.test/api/v1/reach/rows/uk%3Alsoa%3AE01000001?band=saturday&v=abc"),
    { params: Promise.resolve({ lsoaId: "uk:lsoa:E01000001" }) });
  assert.equal(row.status, 200);
  assert.equal(row.headers.get("cache-control"), CACHE);
  assert.ok(urls.some((url) => url.endsWith("/api/v1/reach/meta")));
  assert.ok(urls.some((url) => url.endsWith("/api/v1/reach/rows/uk%3Alsoa%3AE01000001?band=saturday&v=abc")));
});

test("demo data has no reach: meta says so and a row is not found", async () => {
  delete process.env[ENV_KEY];
  const meta = await (await getMeta(new NextRequest("http://web.test/api/v1/reach/meta"))).json();
  assert.equal(meta.available, false);
  assert.equal(meta.reason, "not-loaded");
  const row = await getRow(new NextRequest("http://web.test/api/v1/reach/rows/uk%3Alsoa%3AE01000001"),
    { params: Promise.resolve({ lsoaId: "uk:lsoa:E01000001" }) });
  assert.equal(row.status, 404);
});
