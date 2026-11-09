import type { NextRequest } from "next/server";

import { storyBySlug, storyCsv, storyPeriod } from "@/lib/data-stories";
import { loadStory } from "@/lib/data-stories-data";
import { publicOrigin } from "@/lib/seo";

// Every London area of one data story, ranked (lib/data-stories.ts › storyCsv): the Dataset's distribution.
export async function GET(request: NextRequest, { params }: { params: Promise<{ slug: string }> }) {
  const story = storyBySlug((await params).slug);
  if (!story) return new Response("Not found\n", { status: 404, headers: { "content-type": "text/plain; charset=utf-8" } });
  const loaded = await loadStory(story);
  if (!loaded) return new Response("The evidence service did not answer. Try again in a minute.\n", {
    status: 503, headers: { "content-type": "text/plain; charset=utf-8", "retry-after": "60" },
  });
  const origin = publicOrigin(process.env.CLOSE_KNIT_PUBLIC_URL, request.headers) ?? request.nextUrl.origin;
  const body = storyCsv(story, loaded.built, {
    origin, day: loaded.day, period: storyPeriod(story, loaded.period), demo: loaded.mode === "demo",
  });
  return new Response(body, {
    headers: {
      "content-type": "text/csv; charset=utf-8",
      "content-disposition": `attachment; filename="close-knit-${story.slug}.csv"`,
      "cache-control": "public, max-age=3600",
    },
  });
}
