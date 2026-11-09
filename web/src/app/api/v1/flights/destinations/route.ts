import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import { evidenceServiceUrl, fetchEvidence } from "@/lib/evidence-service";

/** My match › Flights to: destinations with a direct flight from England (flight-destinations.v1). */
export async function GET(request: NextRequest) {
  if (evidenceServiceUrl()) {
    const upstream = await fetchEvidence<unknown>(`/api/v1/flights/destinations${request.nextUrl.search}`, request);
    return NextResponse.json(upstream.body, { status: upstream.status, headers: upstream.headers });
  }
  // No evidence service (preview): no route data, so no destinations rather than made-up ones.
  return NextResponse.json({ schemaVersion: "flight-destinations.v1", results: [], routeSource: null, period: null,
    attribution: [], caveats: ["Flight routes need the evidence service."] });
}
