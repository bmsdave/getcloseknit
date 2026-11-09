import assert from "node:assert/strict";
import test from "node:test";

import { NextRequest } from "next/server";

import { GET } from "../src/app/preview/route";
import { fetchSharedEvidence } from "../src/lib/evidence-service";
import { PREVIEW_HEADER, isPreviewKey, previewCookie, previewHeaders } from "../src/lib/preview";

const KEY = "k".repeat(40);
const previous = { key: process.env.CLOSE_KNIT_PREVIEW_KEY, api: process.env.CLOSE_KNIT_API_URL, fetch: globalThis.fetch };

function restore() {
  for (const [name, value] of [["CLOSE_KNIT_PREVIEW_KEY", previous.key], ["CLOSE_KNIT_API_URL", previous.api]] as const) {
    if (value === undefined) delete process.env[name];
    else process.env[name] = value;
  }
  globalThis.fetch = previous.fetch;
}

const headers = (cookie?: string) => new Headers(cookie ? { cookie } : {});

test("the cookie travels to the API as the preview header, and nothing else does", () => {
  assert.equal(previewCookie(headers(`a=1; ck_preview=${KEY}; b=2`)), KEY);
  assert.deepEqual(previewHeaders(headers(`ck_preview=${KEY}`)), { [PREVIEW_HEADER]: KEY });
  assert.deepEqual(previewHeaders(headers("a=1")), {});
  assert.deepEqual(previewHeaders(headers()), {});
});

test("only the server's key, 32 characters or more, counts", () => {
  assert.equal(isPreviewKey(KEY, KEY), true);
  assert.equal(isPreviewKey(`${KEY}x`, KEY), false);
  assert.equal(isPreviewKey(null, KEY), false);
  assert.equal(isPreviewKey("short", "short"), false);
});

test("the link sets the cookie and leaves the key out of the address; a wrong key clears it", (context) => {
  context.after(restore);
  process.env.CLOSE_KNIT_PREVIEW_KEY = KEY;
  // Behind the page cache the request names the internal host: the redirect must not.
  const right = GET(new NextRequest(`http://localhost:4181/preview?key=${KEY}&reach=E01000001&team=1`,
    { headers: { "x-forwarded-proto": "https" } }));
  assert.equal(right.status, 303);
  assert.equal(right.headers.get("location"), "/?reach=E01000001&team=1");
  assert.equal(right.headers.get("cache-control"), "private, no-store");
  const cookie = right.headers.get("set-cookie") ?? "";
  assert.match(cookie, new RegExp(`^ck_preview=${KEY};`));
  assert.match(cookie, /HttpOnly/i);
  assert.match(cookie, /Secure/i);
  const wrong = GET(new NextRequest("https://getcloseknit.com/preview?key=nope"));
  assert.equal(wrong.headers.get("location"), "/");
  assert.match(wrong.headers.get("set-cookie") ?? "", /^ck_preview=;/);
});

test("the owner's release-wide reads skip the shared minute cache both ways", async (context) => {
  context.after(restore);
  process.env.CLOSE_KNIT_API_URL = "http://api:8000";
  const sent: (string | null)[] = [];
  globalThis.fetch = (async (_url: string, init?: RequestInit) => {
    const preview = new Headers(init?.headers).get(PREVIEW_HEADER);
    sent.push(preview);
    return Response.json({ available: Boolean(preview) });
  }) as typeof fetch;
  const caller = (cookie?: string) => ({ signal: new AbortController().signal, headers: headers(cookie) });
  const path = `/api/v1/reach/meta?test=${Math.random()}`;
  const stranger = await fetchSharedEvidence<{ available: boolean }>(path, caller());
  const owner = await fetchSharedEvidence<{ available: boolean }>(path, caller(`ck_preview=${KEY}`));
  const later = await fetchSharedEvidence<{ available: boolean }>(path, caller());
  assert.deepEqual([stranger.body.available, owner.body.available, later.body.available], [false, true, false]);
  assert.deepEqual(sent, [null, KEY]);
});
