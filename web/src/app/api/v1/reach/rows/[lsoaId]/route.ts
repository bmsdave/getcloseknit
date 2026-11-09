import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import { evidenceServiceUrl, fetchEvidence } from "@/lib/evidence-service";

interface Context {
  params: Promise<{ lsoaId: string }>;
}

// One destination's row: the LSOA id, band and version are all that leaves the browser (docs/reach-map.md).
export async function GET(request: NextRequest, context: Context) {
  if (!evidenceServiceUrl()) return NextResponse.json({ error: "reach-not-loaded" }, { status: 404 });
  const { lsoaId } = await context.params;
  const upstream = await fetchEvidence(`/api/v1/reach/rows/${encodeURIComponent(lsoaId)}${request.nextUrl.search}`, request);
  return NextResponse.json(upstream.body, { status: upstream.status, headers: upstream.headers });
}
