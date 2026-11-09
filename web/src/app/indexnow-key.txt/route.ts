import { connection } from "next/server";

import { indexNowKey } from "@/lib/seo";

/**
 * IndexNow's key file (deploy/tools/indexnow.py names it as keyLocation): the key alone proves the host is ours.
 * Read per request (CLOSE_KNIT_INDEXNOW_KEY is the container's); unset or malformed, a 404.
 */
export async function GET() {
  await connection();
  const key = indexNowKey();
  if (!key) return new Response("Not found\n", { status: 404, headers: { "content-type": "text/plain; charset=utf-8" } });
  return new Response(key, { headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "public, max-age=3600" } });
}
