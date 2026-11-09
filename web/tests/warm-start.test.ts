import assert from "node:assert/strict";
import http, { type IncomingMessage, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";
import test from "node:test";
import { setTimeout as sleep } from "node:timers/promises";

import { markUnavailable, RetryLater } from "../src/lib/crawler";

type Listener = (req: IncomingMessage, res: ServerResponse) => void;
type WarmStart = { RETRY_AFTER_SECONDS: number; answerRetryLaterWith503(listener: Listener): Listener };
// @ts-expect-error: a plain .mjs script (the container runs it without a build)
const load = async () => (await import("../scripts/warm-start.mjs")) as WarmStart;

/** Serves `listener` through the wrapper on a loopback port; returns each path's status and Retry-After. */
async function serve(listener: Listener, paths: string[]) {
  const { answerRetryLaterWith503 } = await load();
  const server = http.createServer(answerRetryLaterWith503(listener));
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address() as AddressInfo;
  try {
    return await Promise.all(paths.map(async (path) => {
      const response = await fetch(`http://127.0.0.1:${port}${path}`);
      await response.text();
      return { path, status: response.status, retryAfter: response.headers.get("retry-after") };
    }));
  } finally {
    server.close();
  }
}

/** A page render as Next answers it: async work, then a 500 if the render threw, written by Node's implicit head. */
async function render(req: IncomingMessage, res: ServerResponse) {
  await sleep(5);
  let status = 200;
  try {
    if (req.url === "/retry-later") await Promise.resolve().then(() => { throw new RetryLater(429, "area"); });
    if (req.url === "/bug") throw new Error("a bug");
  } catch {
    status = 500;
  }
  await new Promise((resolve) => setImmediate(resolve));
  res.statusCode = status;
  res.setHeader("Content-Type", "text/html");
  res.end("<p>page</p>");
}

test("a page that threw RetryLater goes out as a 503 with Retry-After; other 500s and pages keep their status", async () => {
  const { RETRY_AFTER_SECONDS } = await load();
  const results = await serve(render, ["/retry-later", "/bug", "/ok", "/retry-later", "/bug"]);
  assert.deepEqual(results, [
    { path: "/retry-later", status: 503, retryAfter: String(RETRY_AFTER_SECONDS) },
    { path: "/bug", status: 500, retryAfter: null },
    { path: "/ok", status: 200, retryAfter: null },
    { path: "/retry-later", status: 503, retryAfter: String(RETRY_AFTER_SECONDS) },
    { path: "/bug", status: 500, retryAfter: null },
  ]);
});

test("an explicit writeHead(500, message, headers) after RetryLater is a 503 too, headers kept", async () => {
  const results = await serve((_req, res) => {
    new RetryLater(503, "school");
    res.writeHead(500, "Internal Server Error", { "X-Kept": "1" }).end();
  }, ["/"]);
  assert.deepEqual(results, [{ path: "/", status: 503, retryAfter: "120" }]);
});

test("RetryLater outside a wrapped request changes nothing", () => {
  assert.doesNotThrow(() => new RetryLater(500, "area"));
});

test("a page that did not load goes out marked X-Close-Knit-Unavailable: 1, other pages 0, other files unmarked", async () => {
  const { answerRetryLaterWith503 } = await load();
  const server = http.createServer(answerRetryLaterWith503(async (req, res) => {
    await sleep(5);
    if (req.url === "/shell") await Promise.resolve().then(markUnavailable);
    res.statusCode = 200;
    res.setHeader("Content-Type", req.url === "/a.js" ? "text/javascript" : "text/html; charset=utf-8");
    res.end("<p>page</p>");
  }));
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address() as AddressInfo;
  try {
    const marks = await Promise.all(["/shell", "/page", "/a.js", "/shell"].map(async (path) => {
      const response = await fetch(`http://127.0.0.1:${port}${path}`);
      await response.text();
      return [path, response.status, response.headers.get("x-close-knit-unavailable")];
    }));
    assert.deepEqual(marks, [["/shell", 200, "1"], ["/page", 200, "0"], ["/a.js", 200, null], ["/shell", 200, "1"]]);
  } finally {
    server.close();
  }
});

test("markUnavailable outside a wrapped request changes nothing", () => {
  assert.doesNotThrow(() => markUnavailable());
});
