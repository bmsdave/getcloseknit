import { expect, test, type Page } from "./fixtures";

// A price leads to the sales behind it: choose a type's price, "See N flat sales" opens the Recent sales fold
// on the same page, filtered to that type. A type with no sales has no link.
const AREA = "/area/lsoa/E01000001";
test.use({ contextOptions: { reducedMotion: "reduce" } });

async function openPrices(page: Page) {
  await page.goto(AREA);
  const types = page.getByTestId("price-types");
  await expect(types).toBeVisible({ timeout: 30_000 });
  return types;
}

test("a type's price links to its sales, opened and filtered", async ({ page }) => {
  const types = await openPrices(page);
  const flats = types.getByTestId("price-type-F");
  const count = Number(/^([\d,]+) sale/.exec((await flats.locator(".price-type__sales").innerText()).trim())?.[1]?.replace(/,/g, ""));
  expect(count).toBeGreaterThan(0);
  await expect(types.getByTestId("price-type-link")).toHaveCount(0);
  await flats.getByRole("button").click();
  const link = types.getByTestId("price-type-link");
  await expect(link).toHaveText("See recent flat sales");
  await expect(link).toHaveAttribute("href", "?salesType=flat#recent-sales");
  await link.click();
  await expect(page).toHaveURL(/salesType=flat#recent-sales$/);
  const fold = page.getByTestId("market-recent");
  await expect(fold).toHaveJSProperty("open", true);
  const rows = fold.getByTestId("market-sales").locator("tbody tr");
  await expect(rows.first()).toBeVisible();
  const kinds = await rows.locator("td[data-label=Type]").allInnerTexts();
  expect(kinds.length).toBeGreaterThan(0);
  for (const kind of kinds) expect(kind).toMatch(/^Flat/);
  await expect(fold.getByTestId("sales-type-filter")).toContainText("Flats");
});

test("a direct visit to ?salesType=terraced#recent-sales opens the fold on terraced homes", async ({ page }) => {
  await page.goto(`${AREA}?salesType=terraced#recent-sales`);
  const fold = page.getByTestId("market-recent");
  await expect(fold).toHaveJSProperty("open", true, { timeout: 30_000 });
  const kinds = await fold.getByTestId("market-sales").locator("td[data-label=Type]").allInnerTexts();
  for (const kind of kinds) expect(kind).toMatch(/^Terraced/);
  await fold.getByTestId("sales-type-clear").click();
  await expect(page).not.toHaveURL(/salesType/);
});

test("an inherited name in ?salesType= is ignored: the fold opens unfiltered", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(`${AREA}?salesType=toString#recent-sales`);
  const fold = page.getByTestId("market-recent");
  await fold.locator("summary").click({ timeout: 30_000 });
  await expect(fold).toHaveJSProperty("open", true);
  await expect(fold.getByTestId("sales-type-filter")).toHaveCount(0);
  await expect(fold.getByTestId("market-sales").locator("td[data-label=Type]").first()).toBeVisible();
  expect(errors).toEqual([]);
});

test("a type with no sales has no link", async ({ page }) => {
  const types = await openPrices(page);
  for (const code of ["F", "T", "S", "D"]) {
    const item = types.getByTestId(`price-type-${code}`);
    const empty = !/^[1-9][\d,]* sale/.test((await item.locator(".price-type__sales").innerText()).trim());
    await item.getByRole("button").click();
    await expect(types.getByTestId("price-type-link")).toHaveCount(empty ? 0 : 1);
  }
});

test("a type with none among the nearest sales says so", async ({ page }) => {
  await page.route("**/api/v1/areas/*/recent-sales?*", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    const terraced = body.sales[0] ? { ...body.sales[0], propertyType: "T" } : null;
    const sales = Array.from({ length: 50 }, (_, index) => ({ ...terraced, transactionId: `t-${index}`, propertyType: "T", address: `${index + 1} Mock Road` }));
    await route.fulfill({ response, json: { ...body, sales, total: 50, pageSize: 50 } });
  });
  await page.goto(`${AREA}?salesType=flat#recent-sales`);
  const fold = page.getByTestId("market-recent");
  await expect(fold.getByTestId("sales-type-filter")).toHaveText("No flats among the 50 nearest sales.Show all types", { timeout: 30_000 });
  await expect(fold).not.toContainText("No sales recorded here");
  await expect(fold.getByTestId("market-sales")).toHaveCount(0);
});
