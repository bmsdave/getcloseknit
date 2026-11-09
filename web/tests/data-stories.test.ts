import assert from "node:assert/strict";
import test from "node:test";

import type { HierarchyArea } from "../src/lib/area-pages";
import type { GeographyId, ValuePackEntry } from "../src/lib/contracts";
import {
  buildStory, DATA_STORIES, dayLabel, rollUp, STORY_SLUGS, storyCsv, storyCsvPath, storyJsonLd, storyPath, storyPeriod,
} from "../src/lib/data-stories";
import { GUIDE_SLUGS, guidePath } from "../src/lib/guide-slugs";
import { llmsTxt } from "../src/lib/llms-txt";
import { sitemapEntries, sitemapPaths } from "../src/lib/seo";

const area = (geographyId: string, name: string, carrier: HierarchyArea["carrier"], parentId: string | null, friendlyName: string | null = null): HierarchyArea =>
  ({ geographyId: geographyId as GeographyId, name, carrier, parentId: parentId as GeographyId | null, friendlyName, schools: null });
const entry = (geographyId: string, value: number | null, sampleCount: number | null): ValuePackEntry => ({
  geographyId: geographyId as GeographyId, name: geographyId, metricId: "noise", period: "2022-12", value,
  regionPercentile: null, countryPercentile: null, sampleCount, quality: "observed", sourceVersion: "src-test", carrier: "lsoa",
});

// Two boroughs; Camden has two areas, Hackney one; each area two neighbourhoods.
const AREAS: HierarchyArea[] = [
  area("uk:lad:E09000007", "Camden", "lad", null, "Camden"),
  area("uk:lad:E09000012", "Hackney", "lad", null, "Hackney"),
  area("uk:msoa:E02000001", "Camden 001", "msoa", "uk:lad:E09000007", "Hampstead, Heath"),
  area("uk:msoa:E02000002", "Camden 002", "msoa", "uk:lad:E09000007", "Kentish Town"),
  area("uk:msoa:E02000003", "Hackney 001", "msoa", "uk:lad:E09000012", "Stamford Hill"),
  area("uk:lsoa:E01000011", "Camden 001A", "lsoa", "uk:msoa:E02000001"),
  area("uk:lsoa:E01000012", "Camden 001B", "lsoa", "uk:msoa:E02000001"),
  area("uk:lsoa:E01000021", "Camden 002A", "lsoa", "uk:msoa:E02000002"),
  area("uk:lsoa:E01000022", "Camden 002B", "lsoa", "uk:msoa:E02000002"),
  area("uk:lsoa:E01000031", "Hackney 001A", "lsoa", "uk:msoa:E02000003"),
  area("uk:lsoa:E01000032", "Hackney 001B", "lsoa", "uk:msoa:E02000003"),
];
const NOISE = [
  entry("uk:lsoa:E01000011", 0, 300), entry("uk:lsoa:E01000012", 20, 100), // 20×100 / 400 homes = 5%
  entry("uk:lsoa:E01000021", 50, 200), entry("uk:lsoa:E01000022", 10, 200), // 30%
  entry("uk:lsoa:E01000031", 4, 500), entry("uk:lsoa:E01000032", null, null), // 4%, one unknown
];

test("every story has a served layer, sources with licences, and its paths", () => {
  assert.deepEqual(Object.keys(DATA_STORIES).sort(), [...STORY_SLUGS].sort());
  for (const slug of STORY_SLUGS) {
    const story = DATA_STORIES[slug];
    assert.equal(story.slug, slug);
    assert.ok(story.sources.length > 0 && story.sources.every((source) => source.licenceUrl.startsWith("https://") && source.attribution));
    assert.ok(story.method.length > 0);
    assert.equal(storyCsvPath(slug), `/stories/${slug}/data.csv`);
  }
});

test("quiet areas: an area's share is its homes at 55 dB+ over its homes, the quietest first", () => {
  const story = DATA_STORIES["quiet-areas"];
  assert.equal(rollUp(story, NOISE.slice(0, 2))?.value, 5);
  assert.equal(rollUp(story, NOISE.slice(0, 2))?.homes, 400);
  const built = buildStory(story, AREAS, NOISE);
  assert.deepEqual(built.rows.map((row) => [row.rank, row.name, row.borough, row.value]), [
    [1, "Stamford Hill", "Hackney", 4], [2, "Hampstead, Heath", "Camden", 5], [3, "Kentish Town", "Camden", 30],
  ]);
  assert.equal(built.rows[0].neighbourhoods, 1, "the unknown neighbourhood is left out");
  assert.equal(built.rows[1].href, "/area/msoa/E02000001");
  assert.equal(built.meeting, 2);
  // Camden: (0×300 + 20×100 + 50×200 + 10×200) / 800 homes = 17.5%.
  assert.deepEqual(built.boroughs.map((row) => [row.name, row.value, row.meeting, row.areas]), [["Hackney", 4, 1, 1], ["Camden", 17.5, 1, 2]]);
  assert.equal(built.lead, "In 2 of London's 3 areas fewer than 1 home in 4 is exposed to road, rail or aircraft noise of 55 dB or more. The quietest is Stamford Hill in Hackney.");
});

test("greenest areas: the middle neighbourhood, the greenest first, equal figures share a rank", () => {
  const story = DATA_STORIES["greenest-areas"];
  const ranks = [80, 90, 85, 85, 40, 60].map((value, i) => entry(NOISE[i].geographyId, value, null));
  const built = buildStory(story, AREAS, ranks);
  assert.deepEqual(built.rows.map((row) => [row.rank, row.name, row.value]), [[1, "Hampstead, Heath", 85], [1, "Kentish Town", 85], [3, "Stamford Hill", 50]]);
  assert.equal(built.meeting, 2);
  assert.equal(built.rows[0].homes, null);
});

test("no figures: no rows and no lead", () => {
  const built = buildStory(DATA_STORIES["station-minutes"], AREAS, []);
  assert.deepEqual([built.rows, built.boroughs, built.lead], [[], [], null]);
});

test("the CSV carries the story, date, sources and every area, quoted where needed", () => {
  const story = DATA_STORIES["quiet-areas"];
  const csv = storyCsv(story, buildStory(story, AREAS, NOISE), { origin: "https://getcloseknit.com", day: "2026-10-29", period: "2022", demo: false });
  const lines = csv.trimEnd().split("\n");
  assert.equal(lines[0], "# London's quietest areas · Close Knit · https://getcloseknit.com/stories/quiet-areas");
  assert.equal(lines[1], "# Data as of 2026-10-29 · source period 2022");
  assert.match(lines[2], /^# Source: Defra .* Open Government Licence v3\.0/);
  assert.equal(lines[3], "rank,area_code,area_name,ons_name,borough_code,borough,homes_at_55db_pct,neighbourhoods,homes");
  assert.equal(lines[4], "1,E02000003,Stamford Hill,Hackney 001,E09000012,Hackney,4,1,500");
  assert.equal(lines[5], '2,E02000001,"Hampstead, Heath",Camden 001,E09000007,Camden,5,2,400');
  assert.equal(lines.length, 7);
  const demo = storyCsv(story, buildStory(story, AREAS, NOISE), { origin: "http://x", day: null, period: null, demo: true });
  assert.match(demo, /^# .*\n# Demo data: illustrative, not for decisions\n/);
});

test("JSON-LD: an Article and a Dataset with the CSV as its distribution, modified on the release day", () => {
  const story = DATA_STORIES["station-minutes"];
  const data = JSON.parse(storyJsonLd("https://getcloseknit.com", story, { day: "2026-10-29", period: "2026-10", areas: 1002 }));
  const [article, dataset] = data["@graph"];
  assert.equal(data["@context"], "https://schema.org");
  assert.equal(article["@type"], "Article");
  assert.equal(article.dateModified, "2026-10-29");
  assert.equal(article.url, "https://getcloseknit.com/stories/station-minutes");
  assert.equal(dataset["@type"], "Dataset");
  assert.deepEqual(dataset.distribution, { "@type": "DataDownload", encodingFormat: "text/csv", contentUrl: "https://getcloseknit.com/stories/station-minutes/data.csv" });
  assert.deepEqual(dataset.license, ["https://opendatacommons.org/licenses/odbl/1-0/"]);
  assert.equal(dataset.temporalCoverage, "2026-10");
  assert.match(dataset.creditText, /OpenStreetMap contributors/);
  const undated = JSON.parse(storyJsonLd("https://x", story, { day: null, period: null, areas: 0 }))["@graph"][0];
  assert.equal(undated.dateModified, undefined);
  assert.equal(undated.datePublished, story.published);
});

test("periods and days in words", () => {
  assert.equal(storyPeriod(DATA_STORIES["quiet-areas"], "2022-12"), "2022");
  assert.equal(storyPeriod(DATA_STORIES["station-minutes"], "2026-10"), "October 2026");
  assert.equal(storyPeriod(DATA_STORIES["station-minutes"], null), null);
  assert.equal(dayLabel("2026-10-29"), "29 October 2026");
});

test("the sitemap and llms.txt list the stories; their lastmod is the release day", () => {
  const paths = sitemapPaths([]);
  for (const path of ["/stories", ...STORY_SLUGS.map(storyPath)]) assert.ok(paths.includes(path), path);
  const [entry] = sitemapEntries("https://getcloseknit.com", [storyPath("quiet-areas")], "rel-202610291438-x");
  assert.equal(entry.lastModified, "2026-10-29");
  const text = llmsTxt({ origin: "https://getcloseknit.com", guides: GUIDE_SLUGS.map((slug) => ({ path: guidePath(slug), title: slug })), hasApi: false });
  assert.match(text, /^## Data stories$/m);
  for (const slug of STORY_SLUGS) assert.ok(text.includes(`(https://getcloseknit.com${storyPath(slug)})`), slug);
  assert.ok(text.includes("https://getcloseknit.com/stories/quiet-areas/data.csv"));
});
