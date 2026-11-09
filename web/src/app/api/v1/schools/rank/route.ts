import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import { evidenceServiceUrl, fetchEvidence } from "@/lib/evidence-service";
import type { RankResponse } from "@/lib/school-rank";

// The criteria are part of a household's search: POST only, never cached.
const PRIVATE_HEADERS = { "Cache-Control": "no-store" };

/** school-rank.v1 from the evidence API (POST /api/v1/schools/rank). No preview fixture: a ranking needs real figures. */
export async function POST(request: NextRequest) {
  if (!evidenceServiceUrl()) {
    return NextResponse.json({ detail: { error: "evidence-service-unavailable" } }, { status: 503, headers: PRIVATE_HEADERS });
  }
  const body = await request.text();
  const upstream = await fetchEvidence<RankResponse>("/api/v1/schools/rank", request, { method: "POST", body });
  return NextResponse.json(upstream.body, { status: upstream.status, headers: PRIVATE_HEADERS });
}
