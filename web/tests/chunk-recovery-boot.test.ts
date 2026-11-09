import assert from "node:assert/strict";
import { test } from "node:test";
import { runInNewContext } from "node:vm";

import { CHUNK_RECOVERY_BOOT, RECOVERY_WINDOW_MS } from "../src/lib/chunk-recovery-boot";

type Listener = (event: unknown) => void;

function page(href: string, stored: Map<string, string> | null = new Map(), resources: unknown[] = []) {
  const listeners: Record<string, Listener> = {};
  const replaced: string[] = [];
  const history: string[] = [];
  const url = new URL(href);
  const sessionStorage = stored && {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => void stored.set(key, value),
  };
  const context = {
    URL, Date, Number, String,
    window: { sessionStorage },
    performance: { getEntriesByType: () => resources },
    location: { href, pathname: url.pathname, search: url.search, replace: (next: string) => void replaced.push(next) },
    history: { state: null, replaceState: (_state: unknown, _title: string, next: string) => void history.push(next) },
    addEventListener: (name: string, listener: Listener) => { listeners[name] = listener; },
  };
  runInNewContext(CHUNK_RECOVERY_BOOT, context);
  return { listeners, replaced, history, stored };
}

const failedScript = { target: { tagName: "SCRIPT", src: "https://x.test/_next/static/chunks/a.js" } };

test("a chunk that fails to load reloads the page once, asking nginx for a new copy", () => {
  const { listeners, replaced } = page("https://x.test/area/lsoa/E01?a=1#top");
  listeners.error(failedScript);
  assert.deepEqual(replaced, ["https://x.test/area/lsoa/E01?a=1&ck_fresh=1#top"]);
});

test("a file that failed before the listeners existed is found in the resource timings, here and at load", () => {
  const gone = { name: "https://x.test/_next/static/chunks/a.js", responseStatus: 404 };
  assert.equal(page("https://x.test/about", new Map(), [gone]).replaced.length, 1);
  const resources: unknown[] = [];
  const { listeners, replaced } = page("https://x.test/about", new Map(), resources);
  assert.deepEqual(replaced, []);
  resources.push(gone);
  listeners.load({});
  assert.equal(replaced.length, 1);
});

test("resource timings of anyone else's file, a good file or a missing source map do nothing", () => {
  const { replaced } = page("https://x.test/about", new Map(), [
    { name: "https://x.test/_next/static/chunks/a.js", responseStatus: 200 },
    { name: "https://x.test/_next/static/chunks/a.js.map", responseStatus: 404 },
    { name: "https://x.test/api/v1/metrics", responseStatus: 500 },
  ]);
  assert.deepEqual(replaced, []);
});

test("a stylesheet of the app counts, a preload or anyone else's file does not", () => {
  const { listeners, replaced } = page("https://x.test/");
  listeners.error({ target: { tagName: "LINK", rel: "preload", href: "https://x.test/_next/static/media/f.woff2" } });
  listeners.error({ target: { tagName: "SCRIPT", src: "https://elsewhere.test/a.js" } });
  listeners.error({ target: { tagName: "IMG", src: "https://x.test/_next/static/media/a.png" } });
  assert.deepEqual(replaced, []);
  listeners.error({ target: { tagName: "LINK", rel: "stylesheet", href: "https://x.test/_next/static/chunks/a.css" } });
  assert.equal(replaced.length, 1);
});

test("a chunk error from a dynamic import counts", () => {
  for (const reason of [{ name: "ChunkLoadError", message: "x" }, new Error("Failed to load chunk /a.js"), new Error("Loading CSS chunk 1 failed")]) {
    const { listeners, replaced } = page("https://x.test/");
    listeners.unhandledrejection({ reason });
    assert.equal(replaced.length, 1);
  }
  const { listeners, replaced } = page("https://x.test/");
  listeners.unhandledrejection({ reason: new Error("the network is down") });
  listeners.unhandledrejection({});
  assert.deepEqual(replaced, []);
});

test("the guard cannot loop: a second failure on the same URL does nothing, and it passes with time", (context) => {
  const stored = new Map<string, string>();
  const first = page("https://x.test/about", stored);
  first.listeners.error(failedScript);
  const second = page("https://x.test/about", stored);
  second.listeners.error(failedScript);
  assert.equal(second.replaced.length, 0);
  context.mock.method(Date, "now", () => Number(stored.get("ck-recovered:/about?") ?? [...stored.values()][0]) + RECOVERY_WINDOW_MS + 1);
  const later = page("https://x.test/about", stored);
  later.listeners.error(failedScript);
  assert.equal(later.replaced.length, 1);
});

test("blocked storage means no guard, so no reload", () => {
  const { listeners, replaced } = page("https://x.test/about", null);
  listeners.error(failedScript);
  assert.deepEqual(replaced, []);
});

test("the parameter leaves the address bar at once, the rest of the URL kept", () => {
  assert.deepEqual(page("https://x.test/about?a=1&ck_fresh=1#top").history, ["/about?a=1#top"]);
  assert.deepEqual(page("https://x.test/about").history, []);
});
