import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const page = readFileSync(new URL("../src/app/privacy/page.tsx", import.meta.url), "utf8").replace(/\s+/g, " ");

function retentionDays(module: string): number {
  const source = readFileSync(new URL(`../../api/area_api/${module}.py`, import.meta.url), "utf8");
  return Number(/^RETENTION_DAYS = (\d+)$/m.exec(source)?.[1]);
}

test("/privacy states each raw retention as the API keeps it", () => {
  assert.match(page, new RegExp(`usage events for ${retentionDays("usage")} days`));
  assert.match(page, new RegExp(`call notes and ratings for ${retentionDays("call_notes")} days`));
  assert.equal(retentionDays("feedback"), 365);
  assert.equal(retentionDays("site_feedback"), 365);
  assert.match(page, /from the site for 12 months/);
});

test("/privacy says anonymous daily counts outlive the raw events", () => {
  const counts = /<p data-testid="privacy-daily-counts">(.*?)<\/p>/.exec(page)?.[1] ?? "";
  assert.match(counts, /deleted/);
  assert.match(counts, /anonymous daily counts/);
  assert.match(counts, /kept without a time limit/);
  assert.match(counts, /fewer than 3/);
  assert.doesNotMatch(counts, /aggregate|rollup/i, "plain words, not jargon");
});
