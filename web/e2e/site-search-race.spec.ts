import { expect, pause, test } from "./fixtures";
// Enter pressed while the answer for the newest query is still on its way must wait for it, never take the
// first row of the previous query's list ("clifton street" once landed in Clifton South, NG11).

const NG11 = "uk:lsoa:E01000001";
const EC2A = "uk:lsoa:E01000002";
const row = (id: string, label: string, secondaryLabel: string, geographyId: string) => ({
  id, kind: "area", label, secondaryLabel, geographyId, uprn: null, addressId: null, center: [-0.09, 51.52],
});

test("Enter right after typing takes the new query's first row, not the old list's", async ({ page }) => {
  await page.route("**/api/v1/search**", async (route) => {
    const q = new URL(route.request().url()).searchParams.get("q");
    if (q === "clifton street") {
      await pause(600);
      await route.fulfill({ json: { results: [row("street", "Clifton Street", "EC2A · Hackney", EC2A)] } });
    } else {
      await route.fulfill({ json: { results: [row("ng11", "Clifton South", "NG11 · Nottingham", NG11)] } });
    }
  });

  await page.goto("/");
  const search = page.getByRole("combobox", { name: "Search", exact: true });
  await search.fill("clifton");
  await expect(page.getByRole("option", { name: /Clifton South/ })).toBeVisible();
  await search.pressSequentially(" street");
  await search.press("Enter");

  await expect(page).toHaveURL(/selected=uk%3Alsoa%3AE01000002/);
  await expect(page).not.toHaveURL(/E01000001/);
  await expect(search).toHaveValue("Clifton Street");
});
