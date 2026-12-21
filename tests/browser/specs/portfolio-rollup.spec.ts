import { expect, test } from "@playwright/test";

/**
 * Brief 301: every plant at a glance. Mock project (offline web build, three SAMPLE plants). Like-for-like marks (not ranked,
 * with the reason), 4 and 13 week trends, filters kept in the address, drill down plant -> lines -> line page, CSV export, and
 * no sideways scroll on a phone. The name ends in "rollup.spec.ts" so the mock project's testMatch already covers it.
 */

test.describe("portfolio @ 1280", () => {
  test.use({ viewport: { width: 1280, height: 900 } });

  test("three plants and their lines; lines on another definition, stale or untrusted are marked, not ranked", async ({ page }) => {
    await page.goto("/company/portfolio");
    await expect(page.getByRole("heading", { name: "Every plant at a glance" })).toBeVisible();
    await expect(page.getByTestId("sample-note")).toBeVisible();
    await expect(page.getByTestId("like-for-like")).toContainText("kpi-library-3f9a21c4");
    const plants = page.getByRole("table", { name: "Plants" }).getByTestId("dt-row");
    await expect(plants).toHaveCount(3);
    await expect(plants.filter({ hasText: "Akron Assembly" }).locator("[data-rank]").first()).toHaveText("#1");
    await expect(plants.filter({ hasText: "Toledo Moulding" })).toContainText("Not ranked");
    const lines = page.getByRole("table", { name: "Lines" }).getByTestId("dt-row");
    await expect(lines).toHaveCount(6);
    await expect(lines.filter({ hasText: "Extruder 2" })).toContainText("Different KPI definition");
    await expect(lines.filter({ hasText: "Blow moulder" })).toContainText("Stale data");
    await expect(lines.filter({ hasText: "Capper" })).toContainText("not yet trusted");
    await expect(lines.filter({ hasText: "Extruder 2" })).toContainText("Not ranked");
    await expect(page.getByTestId("marked-note")).toContainText("3 lines are marked, not ranked");
    await expect(page.getByRole("img", { name: /OEE over the last 13 weeks/ }).first()).toBeVisible();
    for (const h of ["OEE", "Top loss", "Open critical", "Data"]) await expect(page.getByRole("columnheader", { name: new RegExp(h) }).first()).toBeVisible();
    await expect(page.getByText(/never people/).first()).toBeVisible();
  });

  test("filters live in the address: 4 weeks, compared only, one plant, then through to the line page", async ({ page }) => {
    await page.goto("/company/portfolio");
    await page.getByRole("link", { name: "4 weeks" }).click();
    await expect(page).toHaveURL(/weeks=4/);
    await expect(page.getByRole("img", { name: /OEE over the last 4 weeks/ }).first()).toBeVisible();
    await page.getByRole("link", { name: "Compared only" }).click();
    await expect(page).toHaveURL(/weeks=4&show=compared/);
    await expect(page.getByRole("table", { name: "Lines" }).getByTestId("dt-row")).toHaveCount(3);
    await page.getByRole("table", { name: "Plants" }).getByRole("link", { name: "Dayton Extrusion" }).first().click();
    await expect(page).toHaveURL(/weeks=4&plant=plant-dayton&show=compared/);
    const lines = page.getByRole("table", { name: "Lines" }).getByTestId("dt-row");
    await expect(lines).toHaveCount(1);
    await lines.getByRole("link", { name: /Extruder 1/ }).first().click();
    await expect(page).toHaveURL(/\/lines\/line-d1$/);
  });

  test("a shared address opens the same view", async ({ page }) => {
    await page.goto("/company/portfolio?weeks=4&plant=plant-akron");
    await expect(page.getByRole("combobox", { name: /Plant/ })).toHaveValue("plant-akron");
    await expect(page.getByRole("table", { name: "Lines" }).getByTestId("dt-row")).toHaveCount(2);
  });

  test("exports the view as CSV; the PDF says it needs the API offline", async ({ page }) => {
    await page.goto("/company/portfolio");
    const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Export CSV" }).click()]);
    expect(download.suggestedFilename()).toBe("portfolio-13-weeks.csv");
    await page.getByRole("button", { name: "Export one-page PDF" }).click();
    await expect(page.getByRole("status").filter({ hasText: "needs the Racklore API" })).toBeVisible();
  });
});

test.describe("portfolio @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });
  test("cards with no sideways scroll", async ({ page }) => {
    await page.goto("/company/portfolio");
    await expect(page.getByRole("heading", { name: "Every plant at a glance" })).toBeVisible();
    await expect(page.getByRole("list", { name: /Plants/ })).toBeVisible();
    await expect(page.getByTestId("marked-note")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  });
});
