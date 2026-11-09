import { expect, test, type Page } from "./fixtures";

import { LONDON_AREAS, routeEngland } from "./england-view";
import { seedSearch } from "./wizard";

// A first-time user: the source text eats the panel, two scenarios sit on screen at once, and the panel cannot be
// hidden. The methodology folds behind "About these minutes"; the licence credit stays one visible line; the panel
// collapses to one line; opening My match (desktop) collapses it.
const MAP = "/?mode=real&release=official-2026-06&layer=price-per-square-metre&lat=51.5&lng=-0.12&zoom=9.6&diagnostics=1";
const order = LONDON_AREAS.map((area) => area.id).sort();
const PIN = order[0].slice(8);
const HASH = "0123456789ab";
const VERSION = "fixture00001";
const CREDIT = "Travel times: TTM 2023, Urban Big Data Centre, University of Glasgow (Verduzco Torres and McArthur), Open Government Licence";
const METHOD = "Minutes come from TTM 2023 and are modelled between area centres.";
const band = (id: string, label: string) => ({ id, label, departure: "Tuesday 08:00-09:00", confidence: "normal", status: "ready", version: VERSION, caveat: null });
const META = {
  schemaVersion: "reach-meta.v1", available: true, reason: null, withheld: [], networkReleaseId: "net-1", orderHash: HASH, order,
  points: LONDON_AREAS.map((area) => [area.box[0], area.box[1]]), nationalRailOnly: [], unreachable: 255, capMinutes: 120, rangeMarginMinutes: 10,
  defaultBand: "weekday-am", bands: [band("weekday-am", "Weekday morning"), band("weekday-day", "Weekday midday")],
  transitSource: "all", modes: [{ id: "transit", label: "Public transport", status: "ready", version: null, caveat: null }],
  attribution: CREDIT, caveats: [METHOD],
};

async function routeReach(page: Page) {
  await page.route("**/api/v1/reach/meta**", (route) => route.fulfill({ json: META }));
  await page.route("**/api/v1/reach/rows/**", (route) => {
    const url = new URL(route.request().url());
    const p50 = order.map((_, index) => Math.min(120, index * 3));
    const bytes = (values: number[]) => Buffer.from(values).toString("base64");
    return route.fulfill({
      json: {
        schemaVersion: "reach-row.v1", available: true, reason: null, withheld: [], lsoaId: decodeURIComponent(url.pathname.split("/").pop()!),
        band: url.searchParams.get("band"), matrixVersion: VERSION, orderHash: HASH, encoding: "base64-u8", length: order.length,
        p10: bytes(p50), p50: bytes(p50), p90: bytes(p50),
      },
    });
  });
}

test("the methodology folds, the credit stays, and the panel collapses to one line", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name === "mobile", "a phone's strip is one row with no Hide; its details live in the More sheet");
  await routeEngland(page);
  await routeReach(page);
  await page.goto(`${MAP}&reach=${PIN}&reachMinutes=45`);
  const panel = page.getByTestId("reach-panel");
  await expect(panel).toBeVisible();
  // (a) the credit is one visible line; the methodology is behind a disclosure, closed.
  await expect(page.getByTestId("reach-attribution")).toBeVisible();
  await expect(page.getByTestId("reach-attribution")).toContainText("Open Government Licence");
  {
    const about = page.getByTestId("reach-about");
    await expect(about.getByText("About these minutes")).toBeVisible();
    await expect(page.getByText(METHOD)).toBeHidden();
    await about.getByText("About these minutes").click();
    await expect(page.getByText(METHOD)).toBeVisible();
  }
  // (b) collapse: one summary line, the slider gone, the credit still there (minutes are shown).
  const toggle = page.getByTestId("reach-collapse");
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByTestId("reach-summary")).toHaveText("≤45 min · Public transport · Weekday morning");
  await expect(page.getByTestId("reach-minutes")).toBeHidden();
  await expect(page.getByTestId("reach-attribution")).toBeVisible();
  // It opens again, and a changed limit shows in the summary the next time it folds.
  await toggle.click();
  await page.getByTestId("reach-minutes").focus();
  await page.getByTestId("reach-minutes").press("ArrowLeft");
  await page.getByTestId("reach-minutes").press("ArrowLeft");
  await toggle.click();
  await expect(page.getByTestId("reach-summary")).not.toHaveText(/≤45 min/);
});

test("a new address with 30 minutes says ≤30 min", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name === "mobile", "a phone's strip has no Hide");
  await routeEngland(page);
  await routeReach(page);
  await page.goto(`${MAP}&reach=${PIN}&reachMinutes=45`);
  await expect(page.getByTestId("reach-panel")).toBeVisible();
  await page.goto(`${MAP}&reach=${PIN}&reachMinutes=30`);
  await page.getByTestId("reach-collapse").click();
  await expect(page.getByTestId("reach-summary")).toHaveText("≤30 min · Public transport · Weekday morning");
});

test("opening My match collapses the reach panel on a wide screen", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name === "mobile", "a phone keeps the reach strip; My match is a sheet there");
  await seedSearch(page);
  await routeEngland(page);
  await routeReach(page);
  await page.goto(`${MAP}&reach=${PIN}&reachMinutes=45`);
  await expect(page.getByTestId("reach-minutes")).toBeVisible();
  await page.getByTestId("find-my-area").click();
  await expect(page.getByTestId("match-list")).toBeVisible();
  await expect(page.getByTestId("reach-summary")).toHaveText("≤45 min · Public transport · Weekday morning");
  await expect(page.getByTestId("reach-minutes")).toBeHidden();
  await expect(page.getByTestId("reach-attribution")).toBeVisible();
});

test("on a phone the More sheet keeps the credit line and the methodology stays folded", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "mobile", "the phone's sheet");
  await routeEngland(page);
  await routeReach(page);
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto(`${MAP}&reach=${PIN}&reachMinutes=45`);
  await page.getByTestId("reach-more").click();
  await expect(page.getByTestId("reach-sheet")).toBeVisible();
  const about = page.getByTestId("reach-sheet").getByTestId("reach-about");
  await expect(about).toBeVisible();
  await expect(about).not.toHaveAttribute("open", "");
  await expect(page.getByText(METHOD)).toBeHidden();
  await expect(page.getByText("Open Government Licence").filter({ visible: true }).first()).toBeVisible();
  // The credit is on top, not just in the DOM: the point at its middle belongs to it (the sheet does not cover it).
  const covered = await page.getByTestId("reach-attribution").first().evaluate((node) => {
    const box = node.getBoundingClientRect();
    const top = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
    return !top || !(node === top || node.contains(top));
  });
  expect(covered).toBe(false);
});

test("reach switched on while My match is open starts folded on a wide screen", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name === "mobile", "a phone's match is a sheet");
  await seedSearch(page);
  await routeEngland(page);
  await routeReach(page);
  await page.goto(MAP);
  await page.getByTestId("find-my-area").click();
  await expect(page.getByTestId("match-list")).toBeVisible();
  await page.getByRole("button", { name: /^Show/ }).click();
  await page.getByTestId("reach-toggle").check();
  await expect(page.getByTestId("reach-panel")).toBeVisible();
  await expect(page.getByTestId("reach-summary")).toBeVisible();
  await expect(page.getByTestId("reach-minutes")).toBeHidden();
});
