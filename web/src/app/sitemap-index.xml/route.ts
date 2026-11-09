import { connection } from "next/server";

import { loadRegionsServed } from "@/lib/area-pages-data";
import { serverDefaults } from "@/lib/deployment";
import { homeSitemapSectors } from "@/lib/home-sitemap";
import { areaSitemapIds, areaSitemapPath, homeSitemapPath, PAIR_SITEMAP, releaseDate, siteOrigin, sitemapIndexXml } from "@/lib/seo";

// The sitemap index robots.txt names (lib/seo.ts › robotsRules): the main sitemap, the "<area> vs <area>" pages
// (app/compare/sitemap.ts), the area shards (postcode sectors, each English region outside London:
// app/area/sitemap.ts), then each postcode sector's per-address shard (app/postcode/sitemap.ts). Next writes no index for generateSitemaps itself.
// Each is dated the day the served release was cut: every shard's data pages change with it.
export async function GET() {
  await connection();
  const origin = (await siteOrigin()) ?? "";
  const [regions, sectors, defaults] = await Promise.all([loadRegionsServed(), homeSitemapSectors(), serverDefaults()]);
  const body = sitemapIndexXml([
    `${origin}/sitemap.xml`,
    `${origin}${PAIR_SITEMAP}`,
    ...areaSitemapIds(regions).map((id) => `${origin}${areaSitemapPath(id)}`),
    ...sectors.map((code) => `${origin}${homeSitemapPath(code)}`),
  ], releaseDate(defaults.served?.productReleaseId));
  return new Response(body, { headers: { "content-type": "application/xml; charset=utf-8" } });
}
