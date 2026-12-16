import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 234: the plant, company and department hubs. Mock project (offline web build, sample plants and people, seen as
 * the company admin). Every tab, the drill down to a machine and a person, and the way back.
 */

const tabs = (page: Page, name: string) => page.getByRole("navigation", { name, exact: true }).filter({ visible: true });

test.describe("plant hub @ 1440", () => {
  test("/plant opens the current plant's overview", async ({ page }) => {
    await page.goto("/plant");
    await expect(page).toHaveURL(/\/plant\/plant-akron$/);
    await expect(page.getByTestId("total-oee")).toHaveText("72.9%");          // 219's number, unchanged
    await expect(page.getByTestId("cost-of-downtime")).toContainText("42,300");
    await expect(page.getByTestId("plant-goals")).toContainText("Lakeside plant");
    await expect(page.getByTestId("departments-at-risk")).toContainText("Maintenance and reliability");
    await expect(page.getByTestId("biggest-losses")).toContainText("Equipment failure");
  });

  test("lines: owner and department on each card, down to a machine and across to the department", async ({ page }) => {
    await page.goto("/plant/plant-akron");
    await tabs(page, "Plant hub").getByRole("link", { name: "Lines" }).click();
    await expect(page).toHaveURL(/tab=lines/);
    await expect(page.getByTestId("line-card")).toHaveCount(4);
    const filler = page.locator('[data-line="line-a1"]');
    await expect(filler).toContainText("Taylor Moss");
    await expect(filler).toContainText("Equipment failure");
    await filler.getByText(/^Machines \(/).click();
    await expect(filler.getByRole("link", { name: "Filler PLC cell" })).toHaveAttribute("href", "/machines/mach-filler");
    await filler.getByRole("link", { name: "Production" }).click();
    await expect(page).toHaveURL(/\/departments\/dept-production/);
    await tabs(page, "Department").getByRole("link", { name: "Lines" }).click();
    await expect(page.getByTestId("line-card").filter({ visible: true })).toHaveCount(3);
    await page.getByRole("navigation", { name: "Breadcrumb" }).filter({ visible: true }).getByRole("link", { name: "Akron Assembly" }).click();
    await expect(page).toHaveURL(/\/plant\/plant-akron\?tab=departments/);
  });

  test("departments: all 8 side by side", async ({ page }) => {
    await page.goto("/plant/plant-akron?tab=departments");
    await expect(page.getByTestId("hub-department")).toHaveCount(8);
    await expect(page.locator('[data-department="production"]')).toContainText("Filler line 1");
  });

  test("goals: the plant's cascade", async ({ page }) => {
    await page.goto("/plant/plant-akron?tab=goals");
    const cascade = page.getByRole("list", { name: "Goal cascade" });
    await expect(cascade).toContainText("Lakeside plant");
    await expect(cascade).toContainText("Ana Ruiz");
  });

  test("people: the plant's org tree, down to a scorecard", async ({ page }) => {
    await page.goto("/plant/plant-akron?tab=people");
    const tree = page.getByRole("tree", { name: "Reporting lines" });
    await expect(tree).toContainText("Sam Reyes");
    await expect(tree).not.toContainText("Lee Park");                         // Dayton's
    await tree.getByRole("button", { name: /Taylor Moss/ }).click();
    await expect(page).toHaveURL(/\/team\/u-sup\.filler/);
  });

  test("health: unowned lines and untrusted data", async ({ page }) => {
    await page.goto("/plant/plant-akron?tab=health");
    await expect(page.getByRole("region", { name: "Lines with no owner" })).toContainText("Machining cell");
    await expect(page.getByRole("region", { name: "Lines whose data is not trusted" })).toContainText("No data on 2 weekdays");
  });
});

test.describe("company and department hubs @ 1440", () => {
  test("company has the same tabs across plants", async ({ page }) => {
    await page.goto("/company");
    for (const name of ["Overview", "Lines", "Departments", "Goals", "People", "Health"]) {
      await expect(tabs(page, "Company hub").getByRole("link", { name })).toBeVisible();
    }
    await tabs(page, "Company hub").getByRole("link", { name: "Lines" }).click();
    await expect(page.getByTestId("line-card")).toHaveCount(7);
  });

  test("a department walks down to its people", async ({ page }) => {
    await page.goto("/departments/dept-maintenance?tab=people");
    await page.getByRole("tree", { name: "Reporting lines" }).getByRole("button", { name: /Morgan Diaz/ }).click();
    await expect(page).toHaveURL(/\/team\/u-maint\.akron/);
  });
});
