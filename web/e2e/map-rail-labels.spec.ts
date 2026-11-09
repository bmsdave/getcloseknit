import { expect, test, type Page } from "./fixtures";

// A first-time user could not tell what the sparkle and the wand do, and lost the blue locate button in the
// hatched night map. The two primary buttons say their name; My location is a calm surface with a rim.
const SIZES = [
  { name: "desktop", width: 1280, height: 800 },
  { name: "phone", width: 375, height: 812 },
];

function luminance([r, g, b]: number[]): number {
  const lin = (v: number) => { const s = v / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}
function contrast(a: number[], b: number[]): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}
const rgb = (css: string): number[] => (css.match(/[\d.]+/g) ?? []).slice(0, 3).map(Number);

/** The visible width of a button's text label: a screen-reader-only span is 1px wide. */
async function labelWidth(page: Page, testId: string): Promise<number> {
  return page.getByTestId(testId).locator(".map-round__label").evaluate((node) => node.getBoundingClientRect().width);
}

for (const size of SIZES) {
  for (const theme of ["day", "night"]) {
    test(`${size.name} ${theme}: primary map buttons are labelled and My location stands out`, async ({ page }) => {
      await page.setViewportSize({ width: size.width, height: size.height });
      await page.goto("/");
      await page.evaluate((value) => document.documentElement.setAttribute("data-ui-theme", value), theme);
      const match = page.getByRole("button", { name: "My match" });
      const wand = page.getByRole("button", { name: "Help me choose" });
      await expect(match).toBeVisible();
      await expect(wand).toBeVisible();
      // Visible words, not only a tooltip.
      expect(await labelWidth(page, "find-my-area")).toBeGreaterThan(30);
      expect(await labelWidth(page, "guided-wand")).toBeGreaterThan(30);

      const locate = page.getByTestId("locate-me");
      await expect(locate).toBeEnabled({ timeout: 20_000 });
      const seen = await locate.evaluate((node) => {
        const probe = (css: string, prop: "backgroundColor" | "borderTopColor") => {
          const el = document.createElement("i");
          el.style[prop === "backgroundColor" ? "background" : "borderTop"] = prop === "backgroundColor" ? css : `1px solid ${css}`;
          document.body.append(el);
          const value = getComputedStyle(el)[prop];
          el.remove();
          return value;
        };
        const style = getComputedStyle(node);
        return {
          background: style.backgroundColor, border: style.borderTopColor, borderWidth: style.borderTopWidth,
          surface: probe("var(--surface)", "backgroundColor"), canvas: probe("var(--canvas)", "backgroundColor"),
        };
      });
      expect(seen.background).toBe(seen.surface);
      expect(seen.borderWidth).toBe("1px");
      // WCAG 1.4.11: the button's edge (or fill) against the map ground.
      const edge = Math.max(contrast(rgb(seen.border), rgb(seen.canvas)), contrast(rgb(seen.background), rgb(seen.canvas)));
      expect(edge).toBeGreaterThanOrEqual(3);
    });
  }
}

test("phone: a label collapses to the icon after the first use and is remembered", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/");
  expect(await labelWidth(page, "guided-wand")).toBeGreaterThan(30);
  await page.getByTestId("guided-wand").click();
  await expect(page.getByTestId("guided-search")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("guided-search")).toHaveCount(0);
  expect(await labelWidth(page, "guided-wand")).toBeLessThanOrEqual(2);
  // Still named for a screen reader, and the other button keeps its label.
  await expect(page.getByRole("button", { name: "Help me choose" })).toBeVisible();
  expect(await labelWidth(page, "find-my-area")).toBeGreaterThan(30);
  await page.reload();
  expect(await labelWidth(page, "guided-wand")).toBeLessThanOrEqual(2);
});

test("phone: without storage the labels still show and nothing breaks", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(window, "localStorage", { get() { throw new Error("blocked"); } });
  });
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/");
  expect(await labelWidth(page, "find-my-area")).toBeGreaterThan(30);
  expect(await labelWidth(page, "guided-wand")).toBeGreaterThan(30);
});

type Box = { x: number; y: number; width: number; height: number };
const overlaps = (a: Box, b: Box) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;

for (const size of SIZES) {
  test(`${size.name}: the Help me choose hint points at the wand and covers no rail button`, async ({ page }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("close-knit.intro-dismissed.v1", "1");
      window.localStorage.removeItem("close-knit.guided-hint.v1");
    });
    await page.setViewportSize({ width: size.width, height: size.height });
    await page.goto("/");
    await page.evaluate(() => document.documentElement.setAttribute("data-ui-theme", "night"));
    const hint = page.getByTestId("guided-hint");
    await expect(hint).toBeVisible();
    // The wand shakes (a rotated box is larger than the button): measure it at rest.
    await page.addStyleTag({ content: ".guided-wand { animation: none !important; }" });
    const hintBox = (await hint.boundingBox())!;
    for (const id of ["guided-wand", "find-my-area"]) {
      const box = (await page.getByTestId(id).boundingBox())!;
      expect(overlaps(box, hintBox), `${id} under the hint`).toBe(false);
    }
    expect(hintBox.x).toBeGreaterThanOrEqual(0);
    expect(hintBox.x + hintBox.width).toBeLessThanOrEqual(size.width);
    await page.screenshot({ path: `test-results/rail-hint-${size.name}.png` });
  });
}

test("phone: a raised sheet lays the rail in a row of icons that fits the screen and clears the legend chip", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/");
  // The state map-dock sets when an area's peek is tall; the labels are still unseen.
  await page.locator(".explorer-shell").evaluate((node) => node.setAttribute("data-sheet-high", ""));
  const buttons = page.locator(".map-rail > button");
  const count = await buttons.count();
  expect(count).toBeGreaterThanOrEqual(4);
  const key = await page.locator(".map-key").boundingBox();
  for (let i = 0; i < count; i += 1) {
    const box = (await buttons.nth(i).boundingBox())!;
    expect(box.x, `button ${i} left edge`).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width, `button ${i} right edge`).toBeLessThanOrEqual(375);
    if (key && (await page.locator(".map-key").isVisible())) expect(overlaps(box, key), `button ${i} over the key`).toBe(false);
  }
  expect(await labelWidth(page, "guided-wand")).toBeLessThanOrEqual(2);
});
