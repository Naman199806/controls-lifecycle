import { expect, test } from "@playwright/test";

/**
 * One chart kit (brief 249) on the demo line's KPI page, in mock mode: the loss Pareto and the OEE trend are drawn by
 * the same kit. Every chart has a "show as table" view with the same numbers, a keyboard path, and worse-than-goal in
 * the warning colour. The maths (zero baseline, direction colouring, event placement, table parity) is unit-tested in
 * apps/web/components/charts/charts.test.ts and apps/web/features/chart-theme/theme.test.ts.
 */
const PAGE = "/lines/line-a1/kpis";

test.describe("chart kit", () => {
  test("the Pareto shows as a table with the same numbers and goes back", async ({ page }) => {
    await page.goto(PAGE);
    const chart = page.locator('figure[data-chart="pareto"]').filter({ visible: true }).first();
    await expect(chart).toBeVisible();
    const first = chart.locator("[data-pareto]").first();
    const label = (await first.locator("a, span").first().innerText()).trim();
    await chart.getByRole("button", { name: "Show as table" }).click();
    const table = chart.locator("[data-chart-table]");
    await expect(table).toBeVisible();
    await expect(table.locator("tbody tr").first()).toContainText(label);
    await expect(chart.locator("[data-pareto]")).toHaveCount(0);
    await chart.getByRole("button", { name: "Show as chart" }).click();
    await expect(chart.locator("[data-pareto]").first()).toBeVisible();
  });

  test("the OEE trend: keyboard moves between points and reads the value; table toggle works", async ({ page }) => {
    await page.goto(PAGE);
    await page.locator("summary", { hasText: "OEE per day" }).click();
    const chart = page.locator('figure[data-chart="line"]').filter({ visible: true }).first();
    const plot = chart.getByRole("group", { name: /arrow keys/ });
    await plot.focus();
    await page.keyboard.press("ArrowRight");
    await expect(chart.getByRole("tooltip")).toContainText("%");
    await page.keyboard.press("ArrowRight");
    await expect(chart.getByRole("tooltip")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(chart.getByRole("tooltip")).toHaveCount(0);
    await chart.getByRole("button", { name: "Show as table" }).click();
    await expect(chart.locator("[data-chart-table] tbody tr").first()).toContainText("%");
  });
});
