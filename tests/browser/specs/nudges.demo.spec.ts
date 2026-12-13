import { expect, test } from "@playwright/test";

/** Brief 193: the first-week nudges preview. Mock project (sample people). Nothing is sent from the page. */
test.describe("First-week nudges preview", () => {
  test.beforeEach(({}, info) => { test.skip(info.project.name === "stack", "Sample people are for the mock build."); });

  const card = (page: import("@playwright/test").Page, day: number) => page.locator(`[data-testid="nudge"][data-day="${day}"]`).filter({ visible: true });

  test("shows day 1, 3 and 7, each with one link, and they change with the person", async ({ page }) => {
    await page.goto("/admin/nudges");
    await expect(page.getByRole("heading", { name: "First-week nudges" })).toBeVisible();
    await expect(page.getByText("Nothing is sent")).toBeVisible();
    await expect(card(page, 1)).toContainText("Add your stop log");
    for (const d of [1, 3, 7]) await expect(card(page, d).getByRole("link")).toHaveCount(1);

    await page.getByLabel("Preview for").selectOption({ label: "Engineer, Filler line 1: stop log added, 3 fixes logged" });
    await expect(card(page, 1)).toContainText("Your stop log is 1 day old");
    await expect(card(page, 3)).toContainText("3 fixes are too early to judge");

    await page.getByLabel("Preview for").selectOption({ label: "Line owner, Filler line 1: older fixes came in with the log" });
    await expect(card(page, 7)).toContainText("Results are ready for Filler line 1, Packing line 2");
    await card(page, 7).getByRole("link", { name: "See results" }).click();
    await expect(page).toHaveURL(/\/reports/);
  });
});
