import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import { evidenceServiceUrl, fetchSharedEvidence } from "@/lib/evidence-service";

// The reach map's LSOA order and bands (docs/reach-map.md): real mode proxies the evidence API; demo data has none.
// ?coverage=england asks for England's order (§12.1, §14); anything else is London's.
export async function GET(request: NextRequest) {
  if (evidenceServiceUrl()) {
    const england = request.nextUrl.searchParams.get("coverage") === "england";
    const upstream = await fetchSharedEvidence(england ? "/api/v1/reach/meta?coverage=england" : "/api/v1/reach/meta", request);
    return NextResponse.json(upstream.body, { status: upstream.status, headers: upstream.headers });
  }
  return NextResponse.json({ schemaVersion: "reach-meta.v1", available: false, reason: "not-loaded", withheld: [] });
}
