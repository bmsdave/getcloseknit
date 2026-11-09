import { connection } from "next/server";

import { robotsText, searchIndexable, siteOrigin } from "@/lib/seo";

/** Read per request: CLOSE_KNIT_ACCESS is the container's, not the build's (lib/seo.ts › searchIndexable). */
export async function GET() {
  await connection();
  return new Response(robotsText(await siteOrigin(), searchIndexable()), {
    headers: { "content-type": "text/plain; charset=utf-8" } });
}
