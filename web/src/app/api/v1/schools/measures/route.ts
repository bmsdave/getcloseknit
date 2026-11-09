import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import type { components } from "@/lib/api-types.gen";
import { evidenceServiceUrl, fetchEvidence } from "@/lib/evidence-service";

/** school-measures.v1: what Build your own top can weigh (GET /api/v1/schools/measures). */
export async function GET(request: NextRequest) {
  if (!evidenceServiceUrl()) {
    return NextResponse.json({ detail: { error: "evidence-service-unavailable" } }, { status: 503 });
  }
  const upstream = await fetchEvidence<components["schemas"]["SchoolMeasuresResponse"]>("/api/v1/schools/measures", request);
  return NextResponse.json(upstream.body, { status: upstream.status, headers: upstream.headers });
}
