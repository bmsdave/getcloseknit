import { expect, test } from "./fixtures";

// Visible SEO board items 3 and 6: a ranking My match makes (one neighbourhood per borough, criteria and
// sources on the page) and an "<area> vs <area>" page (one URL per pair, the other order a 301).

test("the families ranking renders in the server HTML with its criteria, sources and My match link", async ({ page, request }) => {
  const html = await (await request.get("/rankings/best-areas-for-families")).text();
  expect(html).toContain("Best areas in London for families");
  expect(html).toContain("Good primary schools within 1.5 km");
  expect(html).toContain('data-testid="match-ranking-row"');

  await page.goto("/rankings/best-areas-for-families");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Best areas in London for families");
  await expect(page.locator('link[rel="canonical"]')).toHaveAttribute("href", /\/rankings\/best-areas-for-families$/);
  const criteria = page.getByTestId("match-ranking-criteria").getByRole("listitem");
  await expect(criteria).toHaveCount(3);
  await expect(criteria.first()).toContainText(/1 · Good primary schools within 1\.5 km\s*\d+%/);
  await expect(page.getByTestId("match-ranking-source-list").getByRole("listitem")).toHaveCount(3);
  const rows = page.getByTestId("match-ranking-top").getByTestId("match-ranking-row");
  expect(await rows.count()).toBeGreaterThan(0);
  // One neighbourhood per borough: no borough twice.
  const boroughs = await page.getByTestId("match-ranking-row").locator("th .area-page__note").allTextContents();
  expect(new Set(boroughs).size).toBe(boroughs.length);
  await expect(page.getByTestId("match-ranking-adjust")).toHaveAttribute("href", /^\/#profile=v3\./);
  await expect(page.getByTestId("match-ranking-page")).not.toContainText(/income|deprivation|ethnic/i);
});

test("a pair page renders both sides on the same rows, canonical in A–Z order; the other order is a 301", async ({ page, request }) => {
  const reverse = await request.get("/compare/westminster-vs-islington", { maxRedirects: 0 });
  expect(reverse.status()).toBe(301);
  expect(reverse.headers().location).toMatch(/\/compare\/islington-vs-westminster$/);
  expect((await request.get("/compare/islington-vs-southwark", { maxRedirects: 0 })).status()).toBe(404);

  const html = await (await request.get("/compare/islington-vs-westminster")).text();
  expect(html).toContain("Islington vs Westminster: house prices, crime and schools");
  expect(html).toContain('data-testid="pair-row-price"');

  await page.goto("/compare/islington-vs-westminster");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Islington vs Westminster: house prices, crime and schools");
  await expect(page.locator('link[rel="canonical"]')).toHaveAttribute("href", /\/compare\/islington-vs-westminster$/);
  const table = page.getByTestId("pair-table");
  await expect(table.locator("tbody tr")).toHaveCount(10);
  await expect(table.locator("thead")).toContainText("Islington");
  await expect(table.locator("thead")).toContainText("Westminster");
  // The demo councils lack some rows: noindex, follow, and out of the pair sitemap.
  await expect(table).toHaveAttribute("data-indexable", "false");
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex, follow/);
  await expect(page.getByTestId("pair-adjust")).toHaveAttribute("href", /^\/#profile=v3\./);
  await expect(page.getByTestId("pair-sources")).toContainText("never a home's value");
});

test("the sitemaps list both rankings and only indexable pairs", async ({ request }) => {
  const main = await (await request.get("/sitemap.xml")).text();
  expect(main).toContain("/rankings/best-areas-for-families</loc>");
  expect(main).toContain("/rankings/cheap-areas-with-good-transport</loc>");
  const index = await (await request.get("/sitemap-index.xml")).text();
  expect(index).toContain("/compare/sitemap.xml</loc>");
  const pairs = await request.get("/compare/sitemap.xml");
  expect(pairs.status()).toBe(200);
  expect(await pairs.text()).not.toContain("islington-vs-westminster");
});

test("both pages fit a phone's width: no sideways scroll of the page", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  for (const path of ["/rankings/cheap-areas-with-good-transport", "/compare/islington-vs-westminster"]) {
    await page.goto(path);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, path).toBeLessThanOrEqual(0);
  }
});
