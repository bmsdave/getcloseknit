import { expect, test } from "./fixtures";

// The wand beside My match: the hint once, the questions, and an ordinary My match list at the end.
test("the wand's questions end in a My match list the person can edit", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("guided-wand").click();
  const wizard = page.getByTestId("guided-search");
  await expect(wizard).toBeVisible();
  await expect(wizard.getByRole("heading")).toHaveText("Are you buying or renting?");
  await wizard.getByRole("button", { name: "Buying" }).click();
  await wizard.getByRole("button", { name: "Next" }).click();
  await wizard.getByLabel("Budget").fill("650000");
  await wizard.getByLabel("Bedrooms").fill("2");
  await wizard.getByRole("button", { name: "Next" }).click();
  await wizard.getByRole("button", { name: "Skip" }).click();
  await wizard.getByRole("button", { name: "Kids at primary" }).click();
  await wizard.getByRole("button", { name: "Next" }).click();
  // The family's school question appears because of that answer.
  await expect(wizard.getByRole("heading")).toHaveText("What matters about schools?");
  await wizard.getByRole("button", { name: "A top primary within a walk" }).click();
  await wizard.getByRole("button", { name: "Next" }).click();
  await expect(wizard.getByRole("heading")).toHaveText("How green should it feel?");
  await wizard.getByRole("button", { name: "Leafy and green" }).click();
  while (await wizard.getByRole("button", { name: "Skip" }).isVisible()) await wizard.getByRole("button", { name: "Skip" }).click();
  await wizard.getByRole("button", { name: "Show my areas" }).click();
  await expect(wizard).toHaveCount(0);
  await expect(page.getByTestId("find-my-area")).toHaveAttribute("data-active", "true");
  await expect(page.getByText("Top primary").first()).toBeVisible();
});

test("closing keeps the search as it was", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("guided-wand").click();
  await page.getByTestId("guided-search").getByRole("button", { name: "Close" }).click();
  await expect(page.getByTestId("guided-search")).toHaveCount(0);
  await expect(page.getByTestId("find-my-area")).toHaveAttribute("data-active", "false");
});

// Once per tab, so a reload finds what the page itself remembered.
const firstTimer = () => {
  window.localStorage.setItem("close-knit.intro-dismissed.v1", "1");
  if (window.sessionStorage.getItem("first-timer")) return;
  window.sessionStorage.setItem("first-timer", "1");
  window.localStorage.removeItem("close-knit.guided-hint.v1");
};

test("a tap elsewhere clears the hint, so it never sits over a card", async ({ page }) => {
  await page.addInitScript(firstTimer);
  await page.goto("/");
  const hint = page.getByTestId("guided-hint");
  await expect(hint).toBeVisible();
  await page.getByTestId("layers-toggle").click();
  await expect(hint).toHaveCount(0);
});

test("the hint shows once, and the wand stays", async ({ page }) => {
  await page.addInitScript(firstTimer);
  await page.goto("/");
  const hint = page.getByTestId("guided-hint");
  await expect(hint).toBeVisible();
  await expect(page.getByTestId("guided-wand")).toHaveAttribute("data-hint", "true");
  await hint.getByRole("button", { name: "Later" }).click();
  await expect(hint).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId("guided-wand")).toBeVisible();
  await expect(page.getByTestId("guided-wand")).toHaveAttribute("data-hint", "false");
  await expect(hint).toHaveCount(0);
});

test("the hint waits for the first-visit card", async ({ page }) => {
  await page.addInitScript(() => window.localStorage.removeItem("close-knit.guided-hint.v1"));
  await page.goto("/");
  await expect(page.getByTestId("intro-card")).toBeVisible();
  await expect(page.getByTestId("guided-hint")).toHaveCount(0);
});
