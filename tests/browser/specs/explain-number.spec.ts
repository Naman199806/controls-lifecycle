import { expect, test } from "@playwright/test";

/** Brief 262: click a KPI number and see where it comes from. Mock mode, on the My lines cards (OEE and downtime
 *  minutes). The contribution arithmetic is unit-tested in apps/web/features/metric-source/explain.test.ts. */
const card = (page: import("@playwright/test").Page) => page.getByTestId("line-card").first();

test.describe("explain this number", () => {
  test("OEE: formula with its cited definition, inputs, data status, trend, and copy as text", async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.goto("/my-lines");
    await card(page).locator('[data-metric="oee"]').click();
    const pop = page.locator('[data-explain-popover="oee"]');
    await expect(pop).toBeVisible();
    await expect(page).toHaveURL(/\/my-lines$/);                       // the click explained; it did not open the card
    await expect(pop.locator("[data-explain-formula]")).not.toBeEmpty();
    await expect(pop.locator("[data-explain-source]")).toContainText("Definition:");
    await expect(pop.locator("[data-explain-inputs]")).toContainText("Run time (min)");
    await expect(pop.locator("[data-explain-data]")).toContainText("Live");
    await expect(pop.locator("[data-explain-trend]")).toContainText("Last 8 weeks");   // a sparkline when weekly values exist, else it says so
    await pop.getByRole("button", { name: "Copy as text" }).click();
    await expect(pop.getByRole("button", { name: "Copied" })).toBeVisible();
    const text = await page.evaluate(() => navigator.clipboard.readText());
    expect(text).toContain("Formula:");
    expect(text).toContain("Definition source:");
    expect(text).toMatch(/Inputs:\r?\n- Run time \(min\): 9,391/);
    await page.keyboard.press("Escape");
    await expect(pop).toHaveCount(0);
  });

  test("downtime minutes: what moved it is the top 3 stops by minutes, added up from the stop log", async ({ page }) => {
    await page.goto("/my-lines");
    await card(page).locator('[data-metric="downtime_minutes"]').first().click();
    const pop = page.locator('[data-explain-popover="downtime_minutes"]');
    await expect(pop).toBeVisible();
    await expect(pop.locator("[data-explain-formula]")).toContainText("overlapping stops count once");
    const moved = pop.locator("[data-explain-moved]");
    await expect(moved).toBeVisible();
    await expect(moved.locator("li")).toHaveCount(3);
    const mins = (await moved.locator("li span:last-child").allTextContents()).map((t) => Number(/^([\d,.]+) min/.exec(t)![1].replace(",", "")));
    expect(mins).toEqual([...mins].sort((a, b) => b - a));            // biggest first
    await expect(moved).toContainText("nothing estimated");
  });

  test("works from the keyboard", async ({ page }) => {
    await page.goto("/my-lines");
    const oee = card(page).locator('[data-metric="oee"]');
    await oee.focus();
    await page.keyboard.press("Enter");
    await expect(page.locator('[data-explain-popover="oee"]')).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.locator('[data-explain-popover="oee"]')).toHaveCount(0);
  });
});
