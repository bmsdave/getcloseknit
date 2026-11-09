import { expect, test, type Page } from "./fixtures";

// The journeys' funnel events (docs/critical-user-journeys.md): what the browser sends to /api/v1/usage.

type Sent = { name: string; props: Record<string, unknown> };

function usageEvents(page: Page): Sent[] {
  const sent: Sent[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname !== "/api/v1/usage") return;
    const body = JSON.parse(request.postData() ?? "{}") as { events?: Sent[] };
    sent.push(...(body.events ?? []));
  });
  return sent;
}

const names = (sent: Sent[]) => sent.map((event) => event.name);

test("journey 1: My match opens, criteria set, a shortlist, an area, then Watch and Share", async ({ page }) => {
  const sent = usageEvents(page);
  await page.goto("/");
  await page.getByTestId("intro-find").click();
  const list = page.getByTestId("match-list");
  await list.getByTestId("budget-max").fill("650k");
  await page.keyboard.press("Enter");
  const top = page.getByTestId("match-top");
  await top.getByTestId("match-row").first().locator(".match-row__main").click();
  const view = page.getByTestId("area-view").filter({ visible: true });
  await expect(view).toBeVisible();
  await page.getByTestId("watch-listings-open").filter({ visible: true }).first().click();
  await expect(page.getByTestId("watch-listings-dialog")).toBeVisible();
  await page.getByTestId("watch-listings-close").click();
  await expect(page.getByTestId("watch-listings-dialog")).toHaveCount(0);
  // A phone's Watch took My match's sheet's place: it comes back on the same area.
  await expect(view).toBeVisible();
  await page.getByTestId("area-view-back").filter({ visible: true }).click();
  await page.getByTestId("share-search").click();
  await page.getByTestId("share-preview").getByRole("button", { name: "Confirm share" }).click();

  // Batches go out every 5 s.
  await expect.poll(() => names(sent), { timeout: 15_000 })
    .toEqual(expect.arrayContaining(["match_open", "match_edit", "match_run", "area_open", "watch_open", "brief_share"]));
  expect(sent.find((event) => event.name === "match_open")?.props).toEqual({ from: "button", first: true });
  expect(sent.find((event) => event.name === "area_open")?.props).toMatchObject({ from: "shortlist", area: expect.stringMatching(/^uk:/) });
  expect(sent.find((event) => event.name === "brief_share")?.props).toMatchObject({ audience: "search" });
  expect(names(sent).filter((name) => name === "match_open")).toHaveLength(1);
  expect(names(sent).some((name) => name.startsWith("wizard_"))).toBe(false);
});

test("journey 3: a home's portal links go through /go with from=home and count the click", async ({ page, context, request }) => {
  // The portal itself is never opened from a test.
  await context.route(/^https:\/\/(www\.)?(rightmove|zoopla|onthemarket)\./, (route) => route.fulfill({ status: 204 }));
  const sent = usageEvents(page);
  await page.goto("/property/100000000001");
  const zoopla = page.getByTestId("property-listings").getByRole("link", { name: /Zoopla/ });
  await expect(zoopla).toHaveAttribute("href", "/go/zoopla?kind=home&postcode=SW1A+1AB&from=home");
  const popup = page.waitForEvent("popup");
  await zoopla.click();
  await (await popup).close();
  await expect.poll(() => sent.filter((event) => event.name === "portal_click").map((event) => event.props), { timeout: 15_000 })
    .toEqual([{ portal: "zoopla", kind: "listings", from: "home", outcode: "SW1A" }]);

  // HEAD (link checkers) gets the same redirect.
  const head = await request.head("/go/zoopla?kind=home&postcode=SW1A+1AB&from=home", { maxRedirects: 0 });
  expect(head.status()).toBe(302);
  expect(head.headers().location).toBe("https://www.zoopla.co.uk/for-sale/property/sw1a/?q=SW1A%201AB");
});

test("Save image counts its format, the page's kind and how it went", async ({ page, isMobile }) => {
  // A phone's share sheet, closed without choosing: the sheet itself never opens from a test.
  await page.addInitScript(() => {
    Object.assign(navigator, { canShare: () => true, share: () => Promise.reject(new DOMException("closed", "AbortError")) });
  });
  const sent = usageEvents(page);
  await page.goto("/sector/W5-1");
  await page.getByTestId("save-image-portrait").click();
  await expect.poll(() => sent.filter((event) => event.name === "share_save").map((event) => event.props), { timeout: 15_000 })
    .toEqual([{ format: "portrait", page: "sector", method: isMobile ? "cancelled" : "download" }]);
});
