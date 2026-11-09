import type { NextRequest } from "next/server";

import { proxyVectorTile } from "@/lib/tile-proxy";

interface Context {
  params: Promise<{ z: string; x: string; y: string }>;
}

// Planning controls (conservation areas and householder Article 4 directions as outlines, from zoom 10).
export async function GET(request: NextRequest, context: Context) {
  return proxyVectorTile(request, "planning-controls", await context.params);
}
