import { NextResponse, type NextRequest } from "next/server";

import { canonicalPairPath } from "@/lib/area-pairs";
import { canonicalApiText, canonicalPath, movedArea } from "@/lib/canonical-path";
import { isTrapPath, springTrap, trapBanned } from "@/lib/crawler-trap";
import { evidenceServiceUrl } from "@/lib/evidence-service";
import { optOutHeaders, searchCrawlerRefused, seoRefused, trainingRefused } from "@/lib/ai-crawlers";

/** Every request: route() below, then the "no AI training" headers while the site reserves it (lib/ai-crawlers.ts). */
export async function proxy(request: NextRequest) {
  const response = await route(request);
  for (const [name, value] of Object.entries(optOutHeaders())) response.headers.set(name, value);
  return response;
}

/**
 * An area code or postcode in another case moves permanently (308) to its canonical page, query kept; a LAD page
 * under its old segment (/area/borough/…), or any page whose query names an old LAD id (uk:borough:…, before step R2
 * of docs/architecture/global-geography.md: /civic?area=, /compare?ids=, /?selected=), moves with a 301 to the
 * current one, as search engines and old shared links know it. The BFF's own API routes (demo data) read an old id in
 * the path or query as the current one, as the API does (real mode: the API itself).
 */
async function route(request: NextRequest): Promise<NextResponse> {
  const { pathname, search } = request.nextUrl;
  // Crawlers that ignore robots.txt (lib/ai-crawlers.ts: flags CLOSE_KNIT_AI_TRAINING_CRAWL, CLOSE_KNIT_SEO_CRAWL,
  // CLOSE_KNIT_REFUSED_SEARCH_CRAWL).
  const agent = request.headers.get("user-agent");
  if (trainingRefused(pathname, agent) || seoRefused(agent) || searchCrawlerRefused(pathname, agent)) {
    return new NextResponse("This crawler may not copy this site's data; see /robots.txt.\n", {
      status: 403, headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" } });
  }
  // The crawler trap (lib/crawler-trap.ts, flag CLOSE_KNIT_TRAP_FREE_CRAWL): a visitor it banned gets 403s for 24 h.
  const trapped = isTrapPath(pathname) && (request.method === "GET" || request.method === "HEAD");
  const banned = trapped ? await springTrap(request.headers) : await trapBanned(request.headers);
  if (banned !== null) {
    return new NextResponse("This address followed a link robots.txt disallows for every crawler and is blocked for 24 hours.\n", {
      status: 403,
      headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store", "Retry-After": String(banned) },
    });
  }
  const query = canonicalApiText(search);
  if (pathname.startsWith("/api/")) {
    // With the API configured the routes pass the id on and the API reads an old one itself (area_alias). A rewrite
    // here would not stay inside Next behind warm-start.mjs (nextUrl names its 127.0.0.1 "localhost", another
    // origin), so Next would fetch it over TLS from its own http port behind Caddy: a 500.
    if (evidenceServiceUrl()) return NextResponse.next();
    const path = canonicalApiText(pathname);
    if (path === pathname && query === search) return NextResponse.next();
    const url = request.nextUrl.clone();
    url.pathname = path;
    url.search = query;
    return NextResponse.rewrite(url);
  }
  // A pair page in the other order (or case) moves for good to its one URL, names in A–Z order (lib/area-pairs.ts).
  const pair = canonicalPairPath(pathname);
  if (pair) {
    const url = request.nextUrl.clone();
    url.pathname = pair;
    return NextResponse.redirect(url, 301);
  }
  const path = canonicalPath(pathname);
  if (!path && query === search) return NextResponse.next();
  const url = request.nextUrl.clone();
  if (path) url.pathname = path;
  url.search = query;
  return NextResponse.redirect(url, movedArea(pathname) || query !== search ? 301 : 308);
}

export const config = {
  // Every page and API route; never Next's own files or static assets (a dot in the last segment).
  matcher: ["/((?!_next/|.*\\.[a-z0-9]+$).*)"],
};
