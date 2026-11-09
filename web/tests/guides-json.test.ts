import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { guidesJson, plainText } from "../scripts/guides-json";
import { GUIDE_ARTICLES } from "../src/components/guide/articles";
import { GUIDE_SLUGS, guidePath } from "../src/lib/guide-slugs";
import { STORY_SLUGS } from "../src/lib/story-slugs";

const FILE = new URL("../../api/area_api/guides.json", import.meta.url);

test("the API's guide text is what the site renders", () => {
  assert.equal(readFileSync(FILE, "utf8"), guidesJson(), "stale: run npx tsx scripts/guides-json.tsx in web/");
});

test("every article, the glossary, connecting an agent and each story are there, in the site's order", () => {
  const guides = JSON.parse(guidesJson());
  assert.deepEqual(guides.map((guide: { slug: string }) => guide.slug),
    [...GUIDE_SLUGS, "glossary", "connect-an-agent", ...STORY_SLUGS.map((slug) => `story-${slug}`)]);
  for (const slug of GUIDE_SLUGS) {
    const guide = guides.find((row: { slug: string }) => row.slug === slug);
    assert.equal(guide.path, guidePath(slug));
    assert.equal(guide.title, GUIDE_ARTICLES[slug].title);
    assert.equal(guide.answer, GUIDE_ARTICLES[slug].answer);
    assert.match(guide.text, /^## Example$/m);
    assert.match(guide.text, /^## The fine print$/m);
    assert.doesNotMatch(guide.text, /<\/?[a-z]+[ >]|&(amp|quot|#x27);/);
  }
});

test("markup becomes plain text with its links and list items", () => {
  assert.equal(plainText(`<p>Fish &amp; <strong>chips</strong>'s <a class="x" href="/guide/crime">guide</a></p><ul><li>One</li><li>Two</li></ul>`),
    "Fish & chips's [guide](/guide/crime)\n\n- One\n- Two");
});
