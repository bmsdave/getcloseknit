import { NextResponse } from "next/server";

import { evidenceServiceUrl, fetchEvidence } from "@/lib/evidence-service";

interface Context { params: Promise<{ iata: string }> }

/** The English airports flying direct to one destination (flight-destination.v1). */
export async function GET(request: Request, context: Context) {
  const { iata } = await context.params;
  if (evidenceServiceUrl()) {
    const upstream = await fetchEvidence<unknown>(`/api/v1/flights/destinations/${encodeURIComponent(iata)}`, request);
    return NextResponse.json(upstream.body, { status: upstream.status, headers: upstream.headers });
  }
  return NextResponse.json({ error: "destination-not-found" }, { status: 404 });
}
