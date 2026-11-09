import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import { homePointFromLookup } from "@/lib/home-point-lookup";
import { isPostcodeQuery, lookupPostcode } from "@/lib/postcode-search";

const PRIVATE_HEADERS = { "Cache-Control": "no-store" };

/**
 * A home postcode's centre for the schools comparison: { postcode, at: [lon, lat] }. The browser posts the
 * postcode here (a body, never the URL, so no log or cache holds it) and only this server asks postcodes.io,
 * so a third party never sees the visitor's postcode with their IP. Nothing is stored.
 */
export async function POST(request: NextRequest) {
  const body = await request.json().catch(() => null) as { postcode?: unknown } | null;
  const postcode = typeof body?.postcode === "string" ? body.postcode : "";
  if (!isPostcodeQuery(postcode)) return NextResponse.json({ error: "invalid-postcode" }, { status: 400, headers: PRIVATE_HEADERS });
  const point = homePointFromLookup(await lookupPostcode(postcode));
  if (!point) return NextResponse.json({ error: "postcode-not-found" }, { status: 404, headers: PRIVATE_HEADERS });
  return NextResponse.json(point, { headers: PRIVATE_HEADERS });
}
