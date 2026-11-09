import type { APIRequestContext, Page } from "@playwright/test";

import { expect, test } from "./fixtures";

// SEO board (visible changes): the answer line, H1 and intro, Browse areas and the FAQ, all in the server HTML.

/** The page's links as the server sends them (no script run): what a crawler sees. */
async function serverLinks(request: APIRequestContext, path: string): Promise<{ html: string; links: Set<string> }> {
  const response = await request.get(path);
  expect(response.status()).toBe(200);
  const html = await response.text();
  return { html, links: new Set([...html.matchAll(/<a [^>]*href="(\/[^"#?]*)"/g)].map((match) => match[1])) };
}

/** The FAQPage JSON-LD on the page, and the questions shown. */
async function faqOf(page: Page, testId: string) {
  const scripts = await page.locator('script[type="application/ld+json"]').allTextContents();
  const faq = scripts.map((text) => JSON.parse(text)).find((data) => data["@type"] === "FAQPage");
  const shown = await page.getByTestId(testId).locator("summary").allTextContents();
  return { faq, shown };
}

test("the home page links every region and every London borough in its server HTML", async ({ request }) => {
  const home = await serverLinks(request, "/");
  const london = await serverLinks(request, "/area/london");
  const boroughs = [...london.links].filter((href) => /^\/area\/lad\/E09\d{6}$/.test(href));
  expect(boroughs.length).toBeGreaterThan(0);
  for (const href of boroughs) expect(home.links, href).toContain(href);
  // Every region /area/england lists is a link (London its own page, the rest their place on /area/england).
  const england = await request.get("/area/england").then((response) => response.text());
  const regions = [...england.matchAll(/data-testid="england-region"/g)].length;
  expect(regions).toBeGreaterThan(0);
  expect(home.html.match(/data-testid="browse-regions"[\s\S]*?<\/ul>/)?.[0].match(/<li>/g)?.length).toBe(regions);
  for (const href of ["/area/london", "/area/england", "/rankings", "/schools"]) expect(home.links).toContain(href);
});

test("a borough page links every one of its areas, the ones past Show all too", async ({ page, request }) => {
  const { html } = await serverLinks(request, "/area/lad/E09000001");
  const list = html.match(/data-testid="borough-areas-list"[\s\S]*?<\/ol>/)?.[0] ?? "";
  const rows = list.match(/data-testid="borough-area"/g)?.length ?? 0;
  const linked = new Set([...list.matchAll(/href="(\/area\/(?:msoa|lsoa)\/E\d{8})"/g)].map((match) => match[1]));
  expect(rows).toBeGreaterThan(0);
  expect(linked.size).toBe(rows);
  await page.goto("/area/lad/E09000001");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Westminster: house prices, crime and schools");
  await expect(page.getByTestId("area-answer")).toContainText("Is Westminster a good place to live?");
});

test("an area page answers \"is it a good place to live\" with ranked facts, then an FAQ its JSON-LD matches", async ({ page, request }) => {
  const { html } = await serverLinks(request, "/area/msoa/E02000001");
  // Server-rendered: the H1, the answer and the FAQ are in the HTML before any script runs.
  expect(html).toContain("Is St James&#x27;s a good place to live?");
  expect(html).toContain('"@type":"FAQPage"');
  await page.goto("/area/msoa/E02000001");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("St James's, SW1A: house prices, crime and schools");
  await expect(page.getByTestId("area-intro")).toContainText(/Homes here sell for a typical £[\d,]+ per m²/);
  const answer = page.getByTestId("area-answer");
  await expect(answer.getByRole("heading", { level: 2 })).toHaveText("Is St James's a good place to live?");
  await expect(answer.getByTestId("area-answer-lead")).toContainText(/crime than \d+% of London's areas/);
  await expect(answer.getByTestId("area-answer-fact")).toHaveCount(5);
  await expect(answer.locator('[data-fact="price"]')).toContainText(/pricier than \d+% of London's areas/);
  await expect(answer.getByTestId("area-answer-sources")).toContainText("never a home's value");
  for (const word of ["great", "nice place", "recommend"]) await expect(answer).not.toContainText(word);
  const { faq, shown } = await faqOf(page, "area-faq");
  expect(shown.length).toBeGreaterThanOrEqual(3);
  expect(shown.length).toBeLessThanOrEqual(5);
  expect(faq.mainEntity.map((entry: { name: string }) => entry.name)).toEqual(shown);
  await page.locator('[data-faq="safety"] summary').click();
  await expect(page.locator('[data-faq="safety"] p')).toContainText("crimes for every 1,000 residents");
});

test("a postcode page: H1 with its search words, and an FAQ that never values a home", async ({ page, request }) => {
  const { html } = await serverLinks(request, "/postcode/SW1A-1AB");
  expect(html).toContain("We never value a home");
  await page.goto("/postcode/SW1A-1AB");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("SW1A 1AB house prices");
  await expect(page.locator(".postcode-intro")).toContainText(/^\d+ recorded sales? since \d{4}/);
  const { faq, shown } = await faqOf(page, "postcode-faq");
  expect(shown.length).toBeGreaterThanOrEqual(3);
  expect(shown.length).toBeLessThanOrEqual(5);
  expect(faq.mainEntity.map((entry: { name: string }) => entry.name)).toEqual(shown);
  const price = page.locator('[data-testid="postcode-faq"] [data-faq="price"]');
  await price.locator("summary").click();
  await expect(price.locator("p")).toContainText("We never value a home: these are achieved prices and area price bands only.");
});
