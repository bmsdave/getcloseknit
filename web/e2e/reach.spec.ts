import { expect, test, type Page, type Request } from "./fixtures";

import { LONDON_AREAS, routeEngland, SOUTH_EAST_AREAS } from "./england-view";

// The reach map (docs/reach-map.md §5). The areas, meta and rows are answered in the browser: every area reaches
// London's first area in minutes rising across the grid, so a slider move changes the mask without a new row.
const MAP = "/?mode=real&release=official-2026-06&layer=price-per-square-metre&lat=51.5&lng=-0.12&zoom=9.6&diagnostics=1";
const order = LONDON_AREAS.map((area) => area.id).sort();
const HASH = "0123456789ab";
const VERSION = "fixture00001";
const band = (id: string, label: string, confidence = "normal", status = "ready") => ({
  id, label, departure: "Tuesday 08:00-09:00", confidence, status, version: status === "ready" ? VERSION : null,
  caveat: confidence === "low" ? "This time band under-reports." : null,
});
const META = {
  schemaVersion: "reach-meta.v1", available: true, reason: null, withheld: [], networkReleaseId: "net-1", orderHash: HASH, order,
  points: LONDON_AREAS.map((area) => [area.box[0], area.box[1]]), nationalRailOnly: [39], unreachable: 255, capMinutes: 120, rangeMarginMinutes: 10,
  defaultBand: "weekday-am",
  bands: [band("weekday-am", "Weekday morning"), band("weekday-day", "Weekday midday"), band("saturday", "Saturday", "low")],
  transitSource: "tfl", modes: [
    { id: "transit", label: "Public transport", status: "ready", version: null, caveat: null },
    { id: "walk", label: "Walk", status: "withheld", version: null, caveat: null },
    { id: "cycle", label: "Cycle", status: "withheld", version: null, caveat: null },
    { id: "car", label: "Drive", status: "withheld", version: null, caveat: null },
  ],
  attribution: "Powered by TfL Open Data",
  caveats: ["Minutes run between neighbourhood centres on TfL timetables. The Overground and Elizabeth line are a frequency approximation."],
};
const WITHHELD = {
  ...META, available: false, reason: "withheld", withheld: ["reachMap"], networkReleaseId: null, orderHash: null, order: null, points: null,
  nationalRailOnly: null, transitSource: null, modes: null, defaultBand: null, bands: null, attribution: null, caveats: null,
};

function bytes(values: number[]) {
  return Buffer.from(values).toString("base64");
}

/** Answers meta and rows; returns every row request's URL. */
async function routeReach(page: Page, meta: unknown = META) {
  const rows: string[] = [];
  await page.route("**/api/v1/reach/meta**", (route) => route.fulfill({ json: meta }));
  await page.route("**/api/v1/reach/rows/**", (route) => {
    const url = new URL(route.request().url());
    rows.push(`${url.pathname}${url.search}`);
    const p50 = order.map((_, index) => Math.min(120, index * 3));
    return route.fulfill({
      json: {
        schemaVersion: "reach-row.v1", available: true, reason: null, withheld: [], lsoaId: decodeURIComponent(url.pathname.split("/").pop()!),
        band: url.searchParams.get("band"), matrixVersion: VERSION, orderHash: HASH, encoding: "base64-u8", length: order.length,
        p10: bytes(p50.map((value) => Math.max(0, value - 3))), p50: bytes(p50), p90: bytes(p50.map((value) => Math.min(120, value + 3))),
      },
    });
  });
  return rows;
}

const fillState = (page: Page, id: string) => page.evaluate((area) =>
  (window as unknown as { __closeKnitFillState?: (id: string) => Record<string, unknown> }).__closeKnitFillState?.(area) ?? {}, id);

/** Waits for the mask to hold state: reachIn on the pin's own area (0 minutes). */
async function masked(page: Page) {
  await expect.poll(async () => (await fillState(page, order[0])).reachIn, { timeout: 30_000 }).toBe(true);
}

test("50 slider moves make no request and repaint the mask; the address follows on release", async ({ page }) => {
  await routeEngland(page);
  const rows = await routeReach(page);
  await page.goto(`${MAP}&reach=${order[0].slice(8)}`);
  await masked(page);
  expect(rows).toHaveLength(1);
  await page.waitForLoadState("networkidle");
  const sent: string[] = [];
  // The page view's own usage beacon lands whenever the page settles; it is not the slider's.
  page.on("request", (request) => { if (!request.url().includes("/api/v1/usage")) sent.push(request.url()); });
  const slider = page.getByTestId("reach-minutes");
  await slider.focus();
  await expect(page.getByTestId("reach-minutes-value")).toHaveText("45 min");
  // Index 20 is 60 minutes: out at 45, in at 60.
  expect((await fillState(page, order[20])).reachIn).toBeFalsy();
  for (let move = 0; move < 50; move += 1) await slider.press(move % 2 ? "ArrowLeft" : "ArrowRight");
  await slider.press("ArrowRight");
  await slider.press("ArrowRight");
  await slider.press("ArrowRight");
  await expect(page.getByTestId("reach-minutes-value")).toHaveText("60 min");
  await expect.poll(async () => (await fillState(page, order[20])).reachIn).toBe(true);
  await expect(page).toHaveURL(/reachMinutes=60/);
  expect(sent).toEqual([]);
  expect(rows).toHaveLength(1);
  await expect(slider).toHaveAttribute("aria-valuetext", "60 minutes");
});

test("a pin and a slide never send the tap: the row names the LSOA and the address holds codes only", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name === "mobile", "the Show card and strip have their own test");
  await routeEngland(page);
  const rows = await routeReach(page);
  const sent: string[] = [];
  const keep = (request: Request) => sent.push(`${request.url()} ${request.postData() ?? ""}`);
  await page.goto(MAP);
  await page.getByRole("button", { name: /^Show/ }).click();
  await page.getByTestId("reach-toggle").check();
  await expect(page.getByTestId("reach-panel")).toBeVisible();
  await page.getByTestId("layers-close").click();
  page.on("request", keep);
  const area = LONDON_AREAS[10];
  const target = await page.evaluate(([west, south, east, north]) => {
    const map = (window as unknown as { __closeKnitMap: { project(at: [number, number]): { x: number; y: number } } }).__closeKnitMap;
    return map.project([(west + east) / 2 + 0.0031, (south + north) / 2 + 0.0017]);
  }, area.box);
  const box = (await page.getByTestId("map-canvas").boundingBox())!;
  const tap = await page.evaluate(({ x, y }) => {
    const map = (window as unknown as { __closeKnitMap: { unproject(at: [number, number]): { lng: number; lat: number } } }).__closeKnitMap;
    const at = map.unproject([x, y]);
    return { lng: at.lng, lat: at.lat };
  }, target);
  await page.mouse.click(box.x + target.x, box.y + target.y);
  await expect(page.getByTestId("reach-line")).toHaveText("Within 45 min of the pin");
  await expect.poll(() => rows.length).toBe(1);
  expect(rows[0]).toBe(`/api/v1/reach/rows/${encodeURIComponent(area.id)}?band=weekday-am&v=${VERSION}`);
  const slider = page.getByTestId("reach-minutes");
  await slider.focus();
  await slider.press("ArrowRight");
  await expect(page).toHaveURL(/reachMinutes=50/);
  await expect(page).toHaveURL(new RegExp(`reach=${area.id.slice(8)}`));
  for (const value of [tap.lat.toFixed(3), tap.lng.toFixed(3)]) {
    expect(sent.filter((request) => request.includes(value))).toEqual([]);
    expect(page.url()).not.toContain(value);
  }
  const saved = await page.evaluate(() => JSON.stringify({ ...window.localStorage }));
  expect(saved).not.toContain("reach=");
  expect(saved).not.toContain(tap.lat.toFixed(3));
});

test("a pin outside London says so and asks for nothing; two pins read both", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name === "mobile", "the desktop panel shows its pins inline");
  await routeEngland(page);
  const rows = await routeReach(page);
  await page.goto(`${MAP}&reach=${order[0].slice(8)}`);
  await masked(page);
  await page.getByTestId("reach-second-pin").click();
  const outside = SOUTH_EAST_AREAS.find((area) => area.box[0] >= 0.1)!;
  const box = (await page.getByTestId("map-canvas").boundingBox())!;
  const point = await page.evaluate(([x, y]) => (window as unknown as { __closeKnitMap: { project(at: [number, number]): { x: number; y: number } } }).__closeKnitMap.project([x, y]),
    [(outside.box[0] + outside.box[2]) / 2, (outside.box[1] + outside.box[3]) / 2]);
  await page.mouse.click(box.x + point.x, box.y + point.y);
  await expect(page.getByTestId("reach-status")).toHaveText("Reach covers London only");
  expect(rows).toHaveLength(1);
  await expect(page.getByTestId("reach-pin-row")).toHaveCount(1);
});

test("a link keeps its band and minutes, shows the area centre, and a weak band its caveat", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name === "mobile", "the desktop panel shows its bands inline");
  await routeEngland(page);
  const rows = await routeReach(page);
  await page.goto(`${MAP}&reach=${order[0].slice(8)}&reachBand=saturday&reachMinutes=30`);
  await masked(page);
  await expect(page.getByTestId("reach-line")).toHaveText("Within 30 min of the pin");
  await expect(page.getByTestId("reach-band-saturday")).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByTestId("reach-caveat")).toBeVisible();
  await expect(page.getByTestId("reach-model-caveat")).toContainText("frequency approximation");
  await expect(page.getByTestId("reach-pin")).toContainText("Area centre");
  await expect(page.getByTestId("reach-attribution")).toHaveText("Powered by TfL Open Data · National Rail not modelled");
  expect(rows[0]).toContain("band=saturday");
});

test("all transport on: walking is a choice of its own, with no bands, and the credit stops naming a gap", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name === "mobile", "the desktop panel shows its choices inline");
  await routeEngland(page);
  const rows = await routeReach(page, {
    ...META, transitSource: "all", nationalRailOnly: [], attribution: "Powered by TfL Open Data · National Rail timetables",
    caveats: ["Minutes run between neighbourhood centres on published timetables."],
    modes: META.modes.map((mode) => (mode.id === "walk"
      ? { ...mode, status: "ready", version: "walk-1", caveat: "Minutes are a street route." } : mode)),
  });
  await page.goto(`${MAP}&reach=${order[0].slice(8)}`);
  await masked(page);
  await expect(page.getByTestId("reach-attribution")).toHaveText("Powered by TfL Open Data · National Rail timetables");
  await expect(page.getByTestId("reach-mode-cycle")).toHaveCount(0);
  await page.getByTestId("reach-mode-walk").click();
  await expect.poll(() => rows.length).toBe(2);
  expect(rows[1]).toContain("mode=walk");
  expect(rows[1]).toContain("v=walk-1");
  await expect(page.getByTestId("reach-bands")).toHaveCount(0);
  await expect(page.getByTestId("reach-mode-caveat")).toHaveText("Minutes are a street route.");
  await expect(page).toHaveURL(/reachMode=walk/);
});

test("street modes off: the panel offers no choice of mode", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name === "mobile", "the desktop panel shows its choices inline");
  await routeEngland(page);
  await routeReach(page);
  await page.goto(`${MAP}&reach=${order[0].slice(8)}`);
  await masked(page);
  await expect(page.getByTestId("reach-modes")).toHaveCount(0);
});

test("flag off: no tick, no panel, no mask, and a reach link says so once", async ({ page }) => {
  await routeEngland(page);
  const rows = await routeReach(page, WITHHELD);
  await page.goto(`${MAP}&reach=${order[0].slice(8)}`);
  await expect(page.getByTestId("map-toast")).toContainText("Reach isn't available yet");
  await expect(page.getByTestId("reach-panel")).toHaveCount(0);
  await expect(page).not.toHaveURL(/reach=/);
  await page.getByRole("button", { name: /^Show/ }).click();
  await expect(page.getByTestId("places-toggle")).toBeAttached();
  await expect(page.getByTestId("reach-toggle")).toHaveCount(0);
  expect(await page.evaluate(() => (window as unknown as { __closeKnitDiagnostics: { layerIds(): string[] } }).__closeKnitDiagnostics.layerIds().includes("reach-mask"))).toBe(false);
  expect(rows).toEqual([]);
});

test("a failed row says so and Try again asks again", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name === "mobile", "the same status line on a phone");
  await routeEngland(page);
  await routeReach(page);
  let failing = true;
  await page.route("**/api/v1/reach/rows/**", (route) => (failing ? route.fulfill({ status: 404, json: { detail: { error: "outside-reach" } } }) : route.fallback()));
  await page.goto(`${MAP}&reach=${order[0].slice(8)}`);
  await expect(page.getByTestId("reach-status")).toContainText("Couldn't load reach");
  failing = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await masked(page);
  await expect(page.getByTestId("reach-status")).toBeHidden();
});

test("on a phone the strip fits 390 px and More opens the bands in a sheet", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await routeEngland(page);
  await routeReach(page);
  await page.goto(`${MAP}&reach=${order[0].slice(8)}`);
  await masked(page);
  await expect(page.getByTestId("reach-minutes")).toBeVisible();
  await expect(page.getByTestId("reach-attribution")).toBeVisible();
  await expect(page.getByTestId("reach-details")).toBeHidden();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  const strip = (await page.getByTestId("reach-panel").boundingBox())!;
  expect(strip.x + strip.width).toBeLessThanOrEqual(390);
  await page.getByTestId("reach-more").click();
  await expect(page.getByTestId("reach-sheet")).toBeVisible();
  await expect(page.getByTestId("reach-band-weekday-day")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
