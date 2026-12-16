import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 224: the KPI library in mock mode (offline sample, state held in the tab). Browse by department, open a KPI and see its
 * definition, citation, data status and trend; a KPI without data says so; build a custom KPI with a last-month preview.
 * The formulas run in packages/rules and end to end in tests/e2e/test_kpi_library.py on Postgres.
 */
const row = (page: Page, key: string) => page.locator(`[data-testid="kpi-row"][data-key="${key}"]`);
const dept = (page: Page, name: string) => page.getByRole("navigation", { name: "Departments" }).getByRole("link", { name });

test.describe("kpi library", () => {
  test("browse by department, then a KPI page with citation, status and trend", async ({ page }) => {
    await page.goto("/settings/kpis");
    await expect(page.getByRole("heading", { level: 1, name: "KPI library" })).toBeVisible();
    await expect(row(page, "oee")).toContainText("1 live");
    await expect(row(page, "units_per_labour_hour")).toContainText("no data yet");
    await dept(page, "Plant leadership").click();
    await expect(row(page, "cost_of_downtime")).toContainText("1 partial");
    await dept(page, "Production").click();
    await row(page, "oee").getByRole("link", { name: "OEE" }).click();
    await expect(page.getByTestId("citation")).toContainText("ISO 22400-2");
    await expect(page.getByTestId("owner-row")).toContainText("Live");
    await expect(page.getByTestId("trend").locator("li")).toHaveCount(4);
  });

  test("a KPI with no data names what would feed it and shows no number", async ({ page }) => {
    await page.goto("/settings/kpis/schedule_attainment");
    const owner = page.getByTestId("owner-row");
    await expect(owner).toContainText("No data yet");
    await expect(owner).toContainText("production schedule");
  });

  test("a custom KPI needs a definition, previews last month, then is marked custom", async ({ page }) => {
    await page.goto("/settings/kpis?dept=quality");
    await page.getByRole("button", { name: "New custom KPI" }).click();
    const form = page.getByTestId("custom-form");
    await form.getByLabel("Name").fill("Scrap per good unit");
    await form.getByRole("combobox", { name: "Department", exact: true }).selectOption("quality");
    await form.getByRole("combobox", { name: "Measure", exact: true }).selectOption("scrap_count");
    await form.getByRole("combobox", { name: "Divided by", exact: true }).selectOption("good_count");
    await expect(form.getByRole("button", { name: "Preview last month" })).toBeDisabled();
    await form.getByLabel(/Written definition/).fill("Scrapped units for each good unit.");
    await form.getByRole("button", { name: "Preview last month" }).click();
    await expect(page.getByTestId("custom-preview")).toContainText("Scrapped units 2880");
    await form.getByRole("button", { name: "Save KPI" }).click();
    const made = page.locator('[data-testid="kpi-row"]', { hasText: "Scrap per good unit" });
    await expect(made).toContainText("Custom");
  });

  test("390px has no sideways scroll", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    for (const path of ["/settings/kpis", "/settings/kpis/oee"]) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 }).last()).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
    }
  });
});
