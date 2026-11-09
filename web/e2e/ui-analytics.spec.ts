import { expect, test, type Page } from "./fixtures";

import { openLayersPanel } from "./evidence";

// Control clicks and panel use (docs/product-analytics.md › Controls and panels): what the browser sends to /api/v1/usage.

type Sent = { name: string; props: Record<string, unknown> };

function usageEvents(page: Page): { sent: Sent[]; bodies: string[] } {
  const sent: Sent[] = [];
  const bodies: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname !== "/api/v1/usage") return;
    bodies.push(request.postData() ?? "");
    const body = JSON.parse(request.postData() ?? "{}") as { events?: Sent[] };
    sent.push(...(body.events ?? []));
  });
  return { sent, bodies };
}

const ofName = (sent: Sent[], name: string) => sent.filter((event) => event.name === name).map((event) => event.props);
const closes = (sent: Sent[], panel: string) => ofName(sent, "panel_close").filter((props) => props.panel === panel);

// A hidden tab sends by sendBeacon, whose body Playwright does not show: with it refused, the page falls back to fetch.
const noBeacon = (page: Page) => page.addInitScript(() => { navigator.sendBeacon = () => false; });

async function hideTab(page: Page) {
  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
}

test("Layers opened and closed with nothing chosen: the button's click and a panel_close saying so", async ({ page }) => {
  const { sent } = usageEvents(page);
  await page.goto("/");
  await openLayersPanel(page);
  await page.getByTestId("topic-group-safety").click();
  await page.getByTestId("layers-close").click();
  await expect.poll(() => closes(sent, "layers"), { timeout: 15_000 }).toHaveLength(1);
  expect(closes(sent, "layers")[0]).toMatchObject({ from: "map.layers", used: false, choices: 0, end: "closed" });
  expect(ofName(sent, "panel_open")).toContainEqual({ panel: "layers", from: "map.layers" });
  expect(ofName(sent, "ui_click")).toEqual(expect.arrayContaining([
    { control: "map.layers" }, { control: "layers.group", value: "safety" }, { control: "map.sheet-close", value: "layers" },
  ]));
});

test("Layers with a choice is used, and the click carries ids, never the words on the page", async ({ page }) => {
  const { sent, bodies } = usageEvents(page);
  await page.goto("/");
  const panel = await openLayersPanel(page);
  await panel.getByTestId("layer-none").click();
  await page.getByTestId("layers-close").click();
  await expect.poll(() => closes(sent, "layers"), { timeout: 15_000 }).toHaveLength(1);
  expect(closes(sent, "layers")[0]).toMatchObject({ used: true, choices: 1 });
  expect(ofName(sent, "ui_click")).toContainEqual({ control: "layers.none" });
  expect(bodies.join("")).not.toMatch(/"None"|Price per m²/);
});

test("Show with an overlay ticked is used; what is typed in a panel is never sent", async ({ page }) => {
  const { sent, bodies } = usageEvents(page);
  await page.goto("/");
  await page.getByTestId("show-toggle").click();
  const panel = page.getByTestId("show-panel");
  await panel.locator("input[type=checkbox]:not(:disabled)").first().click();
  await page.getByTestId("layers-close").click();
  await expect.poll(() => closes(sent, "show"), { timeout: 15_000 }).toHaveLength(1);
  expect(closes(sent, "show")[0]).toMatchObject({ used: true, from: "map.show" });
  expect(ofName(sent, "ui_click").filter((props) => props.control === "show.overlay")).toHaveLength(1);
  await openLayersPanel(page);
  await page.getByTestId("topic-search").fill("secret words 12");
  await page.getByTestId("layers-close").click();
  await expect.poll(() => closes(sent, "layers"), { timeout: 15_000 }).toHaveLength(1);
  expect(closes(sent, "layers")[0]).toMatchObject({ used: false });
  expect(bodies.join("")).not.toContain("secret");
});

test("My match with a budget set is used", async ({ page }) => {
  const { sent } = usageEvents(page);
  await noBeacon(page);
  await page.goto("/");
  await page.getByTestId("find-my-area").click();
  const list = page.getByTestId("match-list");
  await list.getByTestId("budget-max").fill("650k");
  await page.keyboard.press("Enter");
  await expect.poll(() => ofName(sent, "match_edit").length, { timeout: 15_000 }).toBeGreaterThan(0);
  await hideTab(page);
  await expect.poll(() => closes(sent, "match"), { timeout: 15_000 }).toHaveLength(1);
  expect(closes(sent, "match")[0]).toMatchObject({ from: "map.my-match", used: true, end: "hidden" });
});

test("a panel left open when the tab goes away ends with end: hidden", async ({ page }) => {
  const { sent } = usageEvents(page);
  await noBeacon(page);
  await page.goto("/");
  await openLayersPanel(page);
  await hideTab(page);
  await expect.poll(() => closes(sent, "layers"), { timeout: 15_000 }).toHaveLength(1);
  expect(closes(sent, "layers")[0]).toMatchObject({ used: false, end: "hidden" });
});

test("a click on a server-drawn page counts: the listener needs no component of its own", async ({ page }) => {
  const { sent } = usageEvents(page);
  await page.goto("/rankings");
  await page.getByTestId("top-menu-toggle").click();
  await expect.poll(() => ofName(sent, "ui_click"), { timeout: 15_000 }).toContainEqual({ control: "site.menu" });
});

test("Analytics off: clicks and panels send nothing", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("close-knit.analytics.v1", "off"));
  const { sent } = usageEvents(page);
  await page.goto("/");
  await openLayersPanel(page);
  await page.getByTestId("layers-close").click();
  await hideTab(page);
  await page.waitForTimeout(6000);
  expect(sent).toEqual([]);
});
