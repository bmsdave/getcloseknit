import { expect, test } from "./fixtures";

// Data stories (board "Data stories", option A): linked from the Guide, a dated page per story with its table, every
// borough, method, sources and licences, JSON-LD Article + Dataset, and the CSV it names as the distribution.

test("the Guide links the stories; a story page is dated, sourced and downloadable", async ({ page }) => {
  await page.goto("/guide");
  const stories = page.getByTestId("guide-stories");
  await expect(stories.getByRole("link")).toHaveCount(4);
  await stories.getByTestId("guide-story-quiet-areas").click();
  await expect(page).toHaveURL(/\/stories\/quiet-areas$/);

  const story = page.getByTestId("story-page");
  await expect(story.getByRole("heading", { level: 1 })).toHaveText("London's quietest areas");
  await expect(page.getByTestId("story-dated")).toContainText("Defra strategic noise mapping");
  await expect(page.getByTestId("story-lead")).toContainText("The quietest is");
  await expect(page.getByTestId("story-table").locator("tbody tr").first()).toBeVisible();
  await expect(page.getByTestId("story-boroughs").locator("tbody tr").first()).toBeVisible();
  await expect(page.getByTestId("story-sources")).toContainText("Open Government Licence v3.0");
  await expect(page.getByTestId("story-csv")).toHaveAttribute("href", "/stories/quiet-areas/data.csv");
  await expect(page.getByTestId("story-on-map")).toHaveAttribute("href", "/?layer=noise");

  const graphs = await page.locator('script[type="application/ld+json"]').allTextContents();
  const types = graphs.flatMap((text) => {
    const data = JSON.parse(text);
    return (data["@graph"] ?? [data]).map((node: { "@type": string; distribution?: { contentUrl: string } }) => node);
  });
  expect(types.some((node) => node["@type"] === "Article")).toBe(true);
  expect(types.find((node) => node["@type"] === "Dataset")?.distribution?.contentUrl).toMatch(/\/stories\/quiet-areas\/data\.csv$/);

  // Phones: the tables fold, the page never scrolls sideways.
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test("the CSV lists every area under its sources; the index and llms.txt list the stories", async ({ page, request }) => {
  const csv = await request.get("/stories/greenest-areas/data.csv");
  expect(csv.status()).toBe(200);
  expect(csv.headers()["content-type"]).toContain("text/csv");
  const text = await csv.text();
  expect(text).toMatch(/^# London's greenest areas · Close Knit · /);
  expect(text).toContain("# Source: Sentinel-2 L2A (2025)");
  expect(text).toContain("rank,area_code,area_name,ons_name,borough_code,borough,green_and_trees_rank,neighbourhoods,homes");

  expect((await request.get("/stories/no-such-story")).status()).toBe(404);
  expect((await request.get("/stories/no-such-story/data.csv")).status()).toBe(404);

  await page.goto("/stories");
  await expect(page.getByRole("heading", { level: 1, name: "Data stories" })).toBeVisible();
  for (const slug of ["quiet-areas", "greenest-areas", "station-minutes"]) {
    await expect(page.getByTestId(`story-card-${slug}`)).toBeVisible();
  }

  const llms = await (await request.get("/llms.txt")).text();
  expect(llms).toMatch(/^## Data stories$/m);
  expect(llms).toContain("/stories/station-minutes/data.csv");
});
