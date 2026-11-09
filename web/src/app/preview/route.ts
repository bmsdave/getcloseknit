import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import { PREVIEW_COOKIE, PREVIEW_MAX_AGE_SECONDS, isPreviewKey } from "@/lib/preview";

// The owner's preview (lib/preview.ts): the right key sets the cookie, anything else clears it. Either way the browser
// goes on to the map with the rest of the query, so the key leaves the address bar, history and referrers at once.
// The redirect is relative: behind the page cache the request's own URL names the internal host (localhost:4181).
export function GET(request: NextRequest) {
  const query = new URLSearchParams(request.nextUrl.searchParams);
  const key = query.get("key");
  query.delete("key");
  const rest = query.toString();
  const response = new NextResponse(null, { status: 303, headers: { location: rest ? `/?${rest}` : "/" } });
  response.headers.set("cache-control", "private, no-store");
  response.headers.set("referrer-policy", "no-referrer");
  if (isPreviewKey(key)) {
    const https = request.headers.get("x-forwarded-proto") === "https" || request.nextUrl.protocol === "https:";
    response.cookies.set(PREVIEW_COOKIE, key!, {
      httpOnly: true, secure: https, sameSite: "lax", path: "/", maxAge: PREVIEW_MAX_AGE_SECONDS,
    });
  } else {
    response.cookies.delete(PREVIEW_COOKIE);
  }
  return response;
}
