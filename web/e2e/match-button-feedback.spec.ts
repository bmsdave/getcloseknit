import { expect, test } from "./fixtures";

import { seedSearch, typeBudget } from "./wizard";

// A first-time user pressed My match and "nothing happened": the match can take a while. The tap opens the
// panel at once with its status line, the button says it is working (aria-busy), and a second tap sends nothing new.
const SOUTH_BANK_ID = "uk:lsoa:E01000003";

test("My match answers the tap at once: the panel and its busy line open, the button is busy, one request", async ({ page }) => {
  await seedSearch(page);
  let asked = 0;
  await page.route(/\/api\/v1\/matches/, async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    asked += 1;
    await new Promise((resolve) => setTimeout(resolve, 5_000));
    await route.continue().catch(() => undefined);
  });
  // An area is open (the state after a first tap on the map), My match is not.
  await page.goto(`/?selected=${encodeURIComponent(SOUTH_BANK_ID)}`);
  const button = page.getByTestId("find-my-area");
  await expect(button).toBeVisible();
  await expect(button).not.toHaveAttribute("aria-busy", "true");
  // The area's own primary is showing; the round button keeps its primary fill (no plain-chip restyle).
  const fills = () => button.evaluate((node) => {
    const chip = document.createElement("i");
    chip.style.background = "var(--chip)";
    document.body.append(chip);
    const plain = getComputedStyle(chip).backgroundColor;
    chip.remove();
    return { button: getComputedStyle(node).backgroundColor, plain };
  });
  const before = await fills();
  expect(before.button).not.toBe(before.plain);
  await button.click();
  await expect(page.getByTestId("match-list")).toBeVisible({ timeout: 300 });
  await expect(page.getByTestId("match-busy")).toBeVisible({ timeout: 300 });
  await expect(button).toHaveAttribute("aria-busy", "true", { timeout: 300 });
  // Another tap while it works only returns to the panel.
  await button.click();
  await expect(page.getByTestId("match-list")).toBeVisible();
  expect(asked).toBe(1);
  // It is done when the pack arrives: no busy line, no busy button.
  await expect(button).not.toHaveAttribute("aria-busy", "true", { timeout: 15_000 });
  await expect(page.getByTestId("match-busy")).toHaveCount(0);
});

test("an edit that re-matches under shown results rings the button but adds no Finding line", async ({ page }) => {
  await seedSearch(page);
  await page.goto("/?layer=personal-match");
  await expect(page.getByTestId("match-top").getByTestId("match-row").first()).toBeVisible();
  const button = page.getByTestId("find-my-area");
  await page.route(/\/api\/v1\/matches/, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 2_000));
    await route.continue().catch(() => undefined);
  });
  await typeBudget(page, "640k");
  await expect(button).toHaveAttribute("aria-busy", "true");
  await expect(page.getByTestId("match-busy")).toHaveCount(0);
  await expect(page.getByText("Finding your matches…")).toHaveCount(0);
});

test("a retry that meets a plain error (404) stops the busy ring and the retrying line", async ({ page }) => {
  await seedSearch(page);
  let asked = 0;
  await page.route(/\/api\/v1\/matches/, async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    asked += 1;
    // Busy first (it retries after Retry-After 2 s), then a plain error that is not worth retrying.
    if (asked === 1) return route.fulfill({ status: 429, headers: { "retry-after": "2" }, body: "{}" });
    return route.fulfill({ status: 404, body: "{}" });
  });
  await page.goto(`/?selected=${encodeURIComponent(SOUTH_BANK_ID)}`);
  const button = page.getByTestId("find-my-area");
  await button.click();
  await expect(page.getByTestId("match-busy")).toContainText("Busy, retrying");
  await expect.poll(() => asked, { timeout: 10_000 }).toBe(2);
  await expect(button).not.toHaveAttribute("aria-busy", "true", { timeout: 3_000 });
  await expect(page.getByTestId("match-busy")).toHaveCount(0);
});
