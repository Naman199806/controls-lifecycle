import { expect, test } from "@playwright/test";

/**
 * Data you can trust (brief 214) in mock mode: the demo line's sample data health shows a gap on the Filler's good
 * count and a handled counter reset on the Capper. The page lists the problem with since-when, minutes and where to
 * fix; the KPIs that use the signal say "Check this", availability stays "Trusted", and the gap is shown, never
 * filled in. The checks themselves are tested in packages/rules/tests/test_data_quality.py and
 * tests/e2e/test_data_quality_scenarios.py.
 */
const PAGE = "/lines/line-a1/data-health";
const visible = { visible: true } as const;

test.describe("data health", () => {
  test("trust per KPI, the problem with its fix link, and every signal", async ({ page }) => {
    await page.goto(PAGE);
    await expect(page.getByRole("heading", { level: 1, name: "Can I trust this line's numbers?" })).toBeVisible();
    await expect(page.getByText("Sample data").filter(visible).first()).toBeVisible();
    await expect(page.locator("[data-answer]").filter(visible)).toContainText("1 of 4 signals have a problem");
    await expect(page.locator("[data-read-only]").filter(visible)).toContainText("Read-only connection");

    const trust = page.getByRole("region", { name: "Trust per KPI" });
    await expect(trust.locator('[data-kpi-trust="availability"] [data-trust]')).toHaveAttribute("data-trust", "trusted");
    await expect(trust.locator('[data-kpi-trust="performance"] [data-trust]')).toHaveAttribute("data-trust", "check");
    await expect(trust.locator('[data-kpi-trust="performance"]')).toContainText("shown, not filled in");
    await expect(trust.locator('[data-kpi-trust="quality"] [data-trust]')).toHaveAttribute("data-trust", "trusted");

    const problems = page.getByRole("table", { name: "Data problems" });
    const gap = problems.locator('[data-finding="gap"]');
    await expect(gap).toContainText("Filler");
    await expect(gap).toContainText("Gap in the data");
    await expect(gap).toContainText("12 min");
    await expect(gap.getByRole("link", { name: "Check the connection" })).toHaveAttribute("href", "/settings/integrations/connections");
    // A handled counter reset is listed (nothing hidden) but is a note, not a problem.
    await expect(problems.locator('[data-finding="counter_reset"]')).toHaveAttribute("data-severity", "note");

    const signals = page.getByRole("table", { name: "Signals" });
    await expect(signals.getByRole("row")).toHaveCount(5);                 // header + 4 signals
    await expect(signals.locator('[data-signal-status="problem"]')).toHaveCount(1);
  });

  test("a line with no live connection says so and links to connect the data", async ({ page }) => {
    await page.goto("/lines/line-a2/data-health");
    await expect(page.locator("[data-answer]").filter(visible)).toContainText("No live connection is turned on");
    await expect(page.getByText("Nothing to check yet")).toBeVisible();
    await expect(page.getByRole("link", { name: "Connect the line's data" })).toBeVisible();
  });

  test("the line KPIs carry a trust badge with the reason, and the page is reachable from the line tabs", async ({ page }) => {
    await page.goto("/lines/line-a1/kpis");
    const oee = page.locator('[data-trust-kpi="OEE"]').filter(visible).first();
    await expect(oee).toHaveAttribute("data-trust", "check");
    await expect(oee).toHaveAttribute("title", /not filled in/);
    await expect(page.locator('[data-trust-kpi="Availability"]').filter(visible).first()).toHaveAttribute("data-trust", "trusted");
    const warning = page.locator("[data-trust-warning]").filter(visible);
    await expect(warning).toContainText("Check the data behind these numbers");
    await warning.getByRole("link", { name: "See the data health" }).click();
    await expect(page).toHaveURL(/\/lines\/line-a1\/data-health$/);
  });
});

test.describe("data health on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("problems become cards and nothing scrolls sideways", async ({ page }) => {
    await page.goto(PAGE);
    const list = page.getByRole("list", { name: "Data problems" });
    await expect(list.locator('[data-finding="gap"]')).toContainText("Gap in the data");
    await expect(list.getByRole("link", { name: "Check the connection" })).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(1);
  });
});
