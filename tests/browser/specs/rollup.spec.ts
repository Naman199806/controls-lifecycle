import { expect, test } from "@playwright/test";

/**
 * Brief 219: the plant view and the company view. Mock project (offline web build, sample plants). One row per line or
 * plant with trend and data trust, totals that leave untrusted data out and say so, where to help with a reason, the
 * biggest losses with their lines, click through to the line, and no sideways scroll on a phone.
 */

test.describe("plant view @ 1440", () => {
  test("every line in one table, sorted and filtered, with a click through to the line", async ({ page }) => {
    await page.goto("/plants/plant-akron/overview");
    await expect(page.getByTestId("dt-row")).toHaveCount(4);
    for (const h of ["OEE", "Availability", "Downtime", "Recovered", "Reason coverage", "Data", "Overdue", "Projects at risk"]) {
      await expect(page.getByRole("columnheader", { name: new RegExp(h) }).first()).toBeVisible();
    }
    await expect(page.getByRole("img", { name: /OEE over the last 4 weeks/ }).first()).toBeVisible();
    await page.getByRole("columnheader", { name: /OEE \(%\)/ }).getByRole("button").click();
    await expect(page.getByTestId("dt-row").filter({ hasText: /Machining cell|Utilities/ }).first()).toBeVisible();
    await page.getByRole("searchbox", { name: "Search lines" }).fill("Filler");
    await expect(page.getByTestId("dt-row")).toHaveCount(1);
    await page.getByRole("link", { name: "Filler line 1" }).first().click();
    await expect(page).toHaveURL(/\/lines\/line-a1$/);
  });

  test("untrusted lines are left out of the totals and named; help says why", async ({ page }) => {
    await page.goto("/plants/plant-akron/overview");
    await expect(page.getByTestId("excluded-note")).toContainText("Machining cell");
    await expect(page.getByTestId("excluded-note")).toContainText("No data on 2 weekdays");
    await expect(page.getByTestId("rollup-totals")).toContainText("weighted by planned production time");
    // (68.8 x 9600 + 81.2 x 4800) / 14400
    await expect(page.getByTestId("total-oee")).toHaveText("72.9%");
    await expect(page.getByTestId("where-to-help")).toContainText("OEE fell 3 points or more for 2 weeks");
    await expect(page.getByTestId("where-to-help")).toContainText("3 overdue tickets");
    await expect(page.getByTestId("biggest-losses")).toContainText("Equipment failure");
  });
});

test.describe("company view @ 1440", () => {
  test("per plant, weighted totals over trusted plants only, losses with their lines", async ({ page }) => {
    await page.goto("/company");
    await expect(page.getByTestId("dt-row")).toHaveCount(3);
    await expect(page.getByTestId("dt-row").locator('[data-plant-trusted="false"]')).toHaveCount(2); // rows only: hidden phone cards repeat it
    await expect(page.getByTestId("excluded-note")).toContainText("Toledo");
    // Dayton only: (72 x 9000 + 52 x 3000) / 12000
    await expect(page.getByTestId("total-oee")).toHaveText("67.0%");
    await expect(page.getByTestId("biggest-losses")).toContainText("Extruder 2");
    await expect(page.getByTestId("operations-card")).toContainText("Ravi Shah");
    await page.getByRole("link", { name: "Dayton Extrusion" }).first().click();
    await expect(page).toHaveURL(/\/plants\/plant-dayton\/overview$/);
  });
});

test.describe("phone @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });
  for (const path of ["/plants/plant-akron/overview", "/company"]) {
    test(`${path} shows cards with no sideways scroll`, async ({ page }) => {
      await page.goto(path);
      await expect(page.getByTestId("where-to-help")).toBeVisible();
      await expect(page.getByRole("list", { name: /Lines of this plant|Plants of the company/ })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    });
  }
});
