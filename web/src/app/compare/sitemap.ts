import type { MetadataRoute } from "next";
import { connection } from "next/server";

import { pairPath } from "@/lib/area-pairs";
import { indexablePairs } from "@/lib/area-pairs-data";
import { serverDefaults } from "@/lib/deployment";
import { siteOrigin, sitemapEntries } from "@/lib/seo";

/**
 * /compare/sitemap.xml: the "<area> vs <area>" pages that are indexable (both sides have every row), one URL
 * each in A–Z order. A council that did not answer throws (a 500 the crawler retries), never a shorter list.
 */
export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  await connection();
  const origin = (await siteOrigin()) ?? "";
  const [pairs, defaults] = await Promise.all([indexablePairs(), serverDefaults()]);
  return sitemapEntries(origin, pairs.map(pairPath).sort(), defaults.served?.productReleaseId);
}
