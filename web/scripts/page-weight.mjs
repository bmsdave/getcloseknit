#!/usr/bin/env node
/**
 * Server HTML budget for pages people, crawlers and assistants read: each page's raw HTML (markup plus
 * the inline RSC payload) must stay under its type's budget, never over CAP (500 KB), so a fetch gets
 * the words rather than a megabyte of drawing. A home's and an area's page carry the area's sections
 * whole (the seed, packed: lib/section-seed.ts), so theirs are the largest. Prints raw and gzip sizes
 * and exits non-zero when a page is over or does not answer 200.
 *
 *   node scripts/page-weight.mjs                    after `npm run build` (gate.sh does this): starts
 *                                                   `next start` on a spare port, checks the demo pages
 *   node scripts/page-weight.mjs <origin>           the demo pages on a running server instead
 *   node scripts/page-weight.mjs --base <origin>    the live pages (real ids) on a deployed site, e.g.
 *                                                   --base https://getcloseknit.com
 *
 * Every request names itself as team traffic (X-Close-Knit-Team: 1, user agent ck-page-weight).
 */
import { spawn } from "node:child_process";
import { pathToFileURL } from "node:url";
import { gzipSync } from "node:zlib";

/** The most any public page's raw HTML may weigh. */
export const CAP = 500_000;

/**
 * Page type → [demo-build path, live path, budget]. The live paths are real ids that exist in production;
 * null where the demo build has no such page (sectors and postcodes need the real API).
 */
export const PAGE_TYPES = {
  home: ["/", "/", CAP],
  property: ["/property/100000000001", "/property/10070014453", CAP],
  school: ["/school/100001", "/school/100000", CAP],
  "area-lsoa": ["/area/lsoa/E01000001", "/area/lsoa/E01002709", CAP],
  "area-lad": ["/area/lad/E09000001", "/area/lad/E09000033", CAP],
  sector: [null, "/sector/SW1A-1", CAP],
  postcode: [null, "/postcode/SW1A-1AA", CAP],
  about: ["/about", "/about", CAP],
  rankings: ["/rankings", "/rankings", CAP],
  ranking: ["/rankings/most-expensive", "/rankings/most-expensive", CAP],
  agents: ["/agents", "/agents", 150_000],
  guide: ["/guide", "/guide", 150_000],
};

export const HEADERS = { "X-Close-Knit-Team": "1", "User-Agent": "ck-page-weight" };

const kb = (bytes) => `${(bytes / 1000).toFixed(1)} KB`;

async function fetchWhenUp(url, origin, tries) {
  for (let i = 0; ; i++) {
    try { return await fetch(url, { headers: HEADERS }); }
    catch (error) {
      if (i >= tries) throw new Error(`page-weight: no server at ${origin} (${error.message})`);
      await new Promise((resolve) => setTimeout(resolve, 500));
    }
  }
}

async function main(argv) {
  const live = argv[0] === "--base";
  const given = (live ? argv[1] : argv[0])?.replace(/\/+$/, "");
  if (live && !given) throw new Error("page-weight: --base needs an origin, e.g. https://getcloseknit.com");
  const port = Number(process.env.PAGE_WEIGHT_PORT ?? 4291);
  const origin = given ?? `http://127.0.0.1:${port}`;
  const server = given ? null : spawn("npx", ["next", "start", "--hostname", "127.0.0.1", "--port", String(port)], { stdio: "ignore", detached: true });
  const stop = () => { if (server) try { process.kill(-server.pid); } catch { /* already gone */ } };
  let over = 0;
  try {
    for (const [type, [demoPath, livePath, budget]] of Object.entries(PAGE_TYPES)) {
      const path = live ? livePath : demoPath;
      if (!path) { console.log(`skip ${type.padEnd(9)} (no demo page)`); continue; }
      const response = await fetchWhenUp(origin + path, origin, given ? 2 : 60);
      const body = Buffer.from(await response.arrayBuffer());
      const ok = response.status === 200 && body.length < budget;
      if (!ok) over++;
      console.log(`${ok ? "ok  " : "OVER"} ${type.padEnd(9)} ${path} ${response.status} ${kb(body.length)} raw, ${kb(gzipSync(body).length)} gzip (budget ${kb(budget)})`);
    }
  } finally {
    stop();
  }
  return over;
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  main(process.argv.slice(2)).then((over) => process.exit(over ? 1 : 0), (error) => { console.error(error.message); process.exit(1); });
}
