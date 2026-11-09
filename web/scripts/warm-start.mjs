/**
 * The web container's entry (web/Dockerfile, next to the standalone server.js). It starts the Next.js server on a
 * loopback port, reads one URL per page template (scripts/warm-up.mjs) and only then opens the public port with
 * the same request handler, so the first visitor after a deploy or restart meets a warm server. Until then a
 * connection is refused, which Caddy retries for 30 s (deploy/Caddyfile lb_try_duration) and the healthcheck
 * fails, so the port opens after WARM_BUDGET_MS at the latest (the rest of the warm-up goes on behind it).
 * Other regions' data (REGION_PATHS) is read after that, one region at a time behind the open port: all at once
 * right after start-up (8 boroughs, ~20 s, when each region's index sorted ~35,000 names with a new collator per
 * comparison) slowed the first visitors' pages two- to fourfold on production.
 * The public port answers a page that threw RetryLater (src/lib/crawler.ts: a crawler met evidence that did not load)
 * with a 503 and Retry-After instead of Next's 500, since a page cannot set its own status (answerRetryLaterWith503),
 * and marks every HTML page X-Close-Knit-Unavailable: 1 when its evidence did not load (people's "didn't load" page),
 * else 0, for the access log (deploy/tools/crawler_daily.py counts the 1s as shells).
 * A crawler's page gets an ETag and a cacheable Cache-Control, and its recrawl of an unchanged page a 304
 * (cacheableForCrawlers).
 * CLOSE_KNIT_WARM_UP=0 (or a non-production NODE_ENV) starts server.js as it is, RetryLater pages left at 500.
 */
import { AsyncLocalStorage } from "node:async_hooks";
import { createHash } from "node:crypto";
import http from "node:http";
import net from "node:net";
import { pathToFileURL } from "node:url";

import { REGION_PATHS, summary, warm, WARM_PATHS } from "./warm-up.mjs";

const WARM_BUDGET_MS = 20_000;
// Production pages wait on the API, so more at once only queue there: all templates took 29 s one at a time,
// 19 s four at a time, 18 s six at a time.
const CONCURRENCY = 4;
const LISTEN_TIMEOUT_MS = 30_000;
/** The region pass waits this long after the templates, so the first visitors' pages come first. */
const REGION_DELAY_MS = 10_000;

/** How long a crawler is asked to wait before it reads a page that did not load again. */
export const RETRY_AFTER_SECONDS = 120;
/** The key RetryLater calls on globalThis (src/lib/crawler.ts RETRY_LATER_MARK). */
const RETRY_LATER_MARK = Symbol.for("close-knit.retry-later");
/** The key markUnavailable calls on globalThis (src/lib/crawler.ts UNAVAILABLE_MARK), and the header it sets. */
const UNAVAILABLE_MARK = Symbol.for("close-knit.unavailable");
const UNAVAILABLE_HEADER = "X-Close-Knit-Unavailable";
/** The request being answered on the public port, in its async context (answerRetryLaterWith503). */
const requests = new AsyncLocalStorage();

/** How long a crawler may keep a page before it asks again (the ETag then makes the ask a 304 when unchanged). */
export const CRAWLER_MAX_AGE_SECONDS = 3600;
// A crawler, by the word-bounded token and the phones it leaves out that src/lib/crawler.ts and the API's limiter use
// (a script cannot import it): "CUBOT X30" is a phone, whose person must not keep a page from cache.
const CRAWLER_TOKEN = /(?:^|[^a-z0-9_.-])([a-z0-9_.-]*?(?:bot(?![a-z])|crawl|spider|slurp)[a-z0-9_.-]*)/gi;
const NOT_BOTS = new Set(["cubot"]);

function namesBot(userAgent) {
  return [...userAgent.matchAll(CRAWLER_TOKEN)].some((match) => !NOT_BOTS.has(match[1].toLowerCase().split(/[_.-]/)[0]));
}

const publicPort = Number(process.env.PORT) || 4180;
const publicHost = process.env.HOSTNAME || "0.0.0.0";

// Run as the entry (node warm-start.mjs); a test imports it for answerRetryLaterWith503 alone.
if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  if (process.env.CLOSE_KNIT_WARM_UP === "0" || process.env.NODE_ENV !== "production") {
    await import("./server.js");
  } else {
    await startWarm();
  }
}

/**
 * Wraps a request listener so that a 500 from a request in which RetryLater was thrown goes out as a 503 with
 * Retry-After: crawlers read it as "temporary" and keep the page, rather than a server fault. Other 500s stay 500.
 * A request in which markUnavailable was called goes out with X-Close-Knit-Unavailable: 1, any other HTML page with 0
 * (a log line without it is from before the mark). Each request runs in its own async context, which RetryLater and
 * markUnavailable mark through globalThis[RETRY_LATER_MARK] and globalThis[UNAVAILABLE_MARK].
 */
export function answerRetryLaterWith503(listener) {
  globalThis[RETRY_LATER_MARK] ??= () => {
    const request = requests.getStore();
    if (request) request.retryLater = true;
  };
  globalThis[UNAVAILABLE_MARK] ??= () => {
    const request = requests.getStore();
    if (request) request.unavailable = true;
  };
  return (req, res) => {
    const request = { retryLater: false, unavailable: false };
    const writeHead = res.writeHead;
    // Next sets statusCode and lets Node write the head on the first write (its _implicitHeader calls writeHead).
    res.writeHead = function (status, ...rest) {
      if (request.unavailable) this.setHeader(UNAVAILABLE_HEADER, "1");
      else if (String(this.getHeader("content-type") ?? "").startsWith("text/html")) this.setHeader(UNAVAILABLE_HEADER, "0");
      if (request.retryLater && status === 500) {
        this.setHeader("Retry-After", String(RETRY_AFTER_SECONDS));
        return writeHead.call(this, 503, ...(typeof rest[0] === "string" ? rest.slice(1) : rest));
      }
      return writeHead.call(this, status, ...rest);
    };
    return requests.run(request, () => listener(req, res));
  };
}

/**
 * Wraps a request listener so that a crawler's GET of a page that answers 200 is held whole, then goes out with a
 * strong ETag (a digest of the body) and Cache-Control public for CRAWLER_MAX_AGE_SECONDS, Vary User-Agent added; a
 * request whose If-None-Match names that ETag gets a 304 with no body, so recrawling an unchanged page costs a few
 * bytes. Pages are the same for everyone (no login, no personal data), so this is safe; people's pages, API answers
 * (they set their own caching), errors and other methods pass as Next sent them.
 */
export function cacheableForCrawlers(listener) {
  return (req, res) => {
    const path = (req.url ?? "/").split("?")[0];
    if (req.method !== "GET" || path.startsWith("/api/") || path.startsWith("/_next/")
      || !namesBot(req.headers["user-agent"] ?? "")) {
      return listener(req, res);
    }
    const { writeHead, write, end } = res;
    const chunks = [];
    let head = null;
    const send = () => {
      res.writeHead = writeHead;
      res.write = write;
      res.end = end;
      const body = Buffer.concat(chunks);
      if (!res.headersSent && (head?.[0] ?? res.statusCode) === 200 && !res.getHeader("set-cookie")) {
        const etag = `"${createHash("sha256").update(body).digest("base64url").slice(0, 22)}"`;
        res.setHeader("ETag", etag);
        res.setHeader("Cache-Control", `public, max-age=${CRAWLER_MAX_AGE_SECONDS}`);
        const vary = res.getHeader("vary");
        res.setHeader("Vary", vary ? `${vary}, User-Agent` : "User-Agent");
        if (String(req.headers["if-none-match"] ?? "").split(/\s*,\s*/).includes(etag)) {
          for (const name of ["content-length", "content-type", "content-encoding", "transfer-encoding"]) res.removeHeader(name);
          writeHead.call(res, 304);
          return end.call(res);
        }
      }
      if (head) writeHead.apply(res, head);
      return end.call(res, body);
    };
    res.writeHead = function (...args) {
      head = args;
      return this;
    };
    res.write = function (chunk, encoding, callback) {
      chunks.push(Buffer.from(chunk, typeof encoding === "string" ? encoding : undefined));
      if (typeof (callback ?? encoding) === "function") (callback ?? encoding)();
      return true;
    };
    res.end = function (chunk, encoding, callback) {
      if (typeof chunk === "function") [callback, chunk] = [chunk, undefined];
      if (typeof encoding === "function") [callback, encoding] = [encoding, undefined];
      if (chunk) chunks.push(Buffer.from(chunk, typeof encoding === "string" ? encoding : undefined));
      send();
      if (callback) callback();
      return this;
    };
    return listener(req, res);
  };
}

async function startWarm() {
  const started = performance.now();
  const innerPort = publicPort + 1;
  const inner = `http://127.0.0.1:${innerPort}`;
  // server.js reads PORT and HOSTNAME once, then creates its one HTTP server: keep that server to serve the
  // public port with the same handlers later.
  process.env.PORT = String(innerPort);
  process.env.HOSTNAME = "127.0.0.1";
  // Next's own SIGTERM handling would close only the loopback server and exit mid-request: stop closes both
  // (finishing the requests in flight), as Next did with its one server.
  process.env.NEXT_MANUAL_SIG_HANDLE = "1";
  const servers = [];
  const stop = (code) => () => Promise.all(servers.map((server) => new Promise((resolve) => server.close(() => resolve()))))
    .then(() => process.exit(code));
  process.once("SIGTERM", stop(143));
  process.once("SIGINT", stop(130));
  const createServer = http.createServer;
  let nextServer = null;
  http.createServer = (...args) => {
    http.createServer = createServer;
    nextServer = createServer(...args);
    servers.push(nextServer);
    return nextServer;
  };
  await import("./server.js");
  await listening(innerPort);

  const pages = warm(inner, WARM_PATHS, { concurrency: CONCURRENCY })
    .then((results) => console.log(summary("templates", results, Math.round(performance.now() - started))));
  const capped = await Promise.race([pages.then(() => false), sleep(WARM_BUDGET_MS).then(() => true)]);
  if (capped) console.warn(`warm-up: still running after ${WARM_BUDGET_MS} ms; opening the port`);
  servers.push(openPublic(nextServer, innerPort));
  console.log(`warm-up: serving ${publicHost}:${publicPort} after ${Math.round(performance.now() - started)} ms`);
  // Then the other regions' data, one region at a time once the templates are done, behind the open port.
  void pages.then(() => sleep(REGION_DELAY_MS)).then(async () => {
    const regionsStarted = performance.now();
    const results = await warm(inner, REGION_PATHS, { concurrency: 1 });
    console.log(summary("regions", results, Math.round(performance.now() - regionsStarted)));
  });
}

/** The public port, served by Next's own handlers; a plain TCP relay to the loopback port if they were not caught. */
function openPublic(nextServer, innerPort) {
  let server;
  if (nextServer) {
    server = http.createServer();
    for (const listener of nextServer.listeners("request")) {
      server.on("request", answerRetryLaterWith503(cacheableForCrawlers(listener)));
    }
    for (const listener of nextServer.listeners("upgrade")) server.on("upgrade", listener);
    server.keepAliveTimeout = nextServer.keepAliveTimeout;
  } else {
    console.error("warm-up: Next.js did not create its server through http.createServer; relaying the public port over TCP");
    server = net.createServer((socket) => {
      const upstream = net.connect(innerPort, "127.0.0.1");
      socket.pipe(upstream).pipe(socket);
      socket.on("error", () => upstream.destroy());
      upstream.on("error", () => socket.destroy());
    });
  }
  server.on("error", (error) => {
    console.error("warm-up: cannot open the public port", error);
    process.exit(1);
  });
  server.listen(publicPort, publicHost);
  return server;
}

/** Resolves once something accepts connections on 127.0.0.1:`port`; exits the process after LISTEN_TIMEOUT_MS. */
async function listening(port) {
  const deadline = Date.now() + LISTEN_TIMEOUT_MS;
  while (Date.now() < deadline) {
    const open = await new Promise((resolve) => {
      const socket = net.connect(port, "127.0.0.1", () => { socket.end(); resolve(true); });
      socket.on("error", () => resolve(false));
    });
    if (open) return;
    await sleep(100);
  }
  console.error(`warm-up: the Next.js server did not listen on ${port} within ${LISTEN_TIMEOUT_MS} ms`);
  process.exit(1);
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms).unref());
}
