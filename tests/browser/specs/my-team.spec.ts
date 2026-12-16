import { expect, test } from "@playwright/test";

/**
 * Brief 226: manager views. Mock project (offline web build, sample plant where you are the plant director). My team with
 * both toggles and an expanded report, projects under me as table, board and timeline, a department page and 1:1 prep.
 */

test.describe("my team @ 1440", () => {
  test("direct reports, everyone under me, expand a report, filter, and why things slip", async ({ page }) => {
    await page.goto("/team");
    const rows = page.getByTestId("person-row");
    await expect(rows).toHaveCount(3);                                        // Maria, Priya, Quinn in name order
    await expect(rows.first()).toContainText("Maria Santos");
    await page.getByRole("button", { name: "Show reports of Maria Santos" }).click();
    await expect(rows).toHaveCount(5);
    await expect(rows.filter({ hasText: "Ana Ruiz" })).toContainText("MTBF: no data yet");
    await page.getByRole("button", { name: "Everyone under me" }).click();
    await expect(rows).toHaveCount(6);
    await page.getByRole("combobox", { name: "Department" }).selectOption({ label: "Quality" });
    await expect(rows).toHaveCount(1);
    await page.getByRole("button", { name: "Direct", exact: true }).click();
    await expect(page.getByTestId("slips")).toContainText("No check-in in 3 weeks");
    await expect(page.getByTestId("slips")).toContainText("worse 3 weeks running");
    await expect(page.getByTestId("dotted")).toContainText("Wei Chen");
  });

  test("projects under me as a table, board and timeline, grouped by goal", async ({ page }) => {
    await page.goto("/team");
    await page.getByRole("link", { name: "Projects under me" }).click();
    await expect(page.getByTestId("project-row")).toHaveCount(5);
    await page.getByRole("combobox", { name: "Group by" }).selectOption({ label: "Goal" });
    await expect(page.getByRole("columnheader", { name: /No goal \(2\)/ })).toBeVisible();
    await page.getByRole("button", { name: "Board" }).click();
    await expect(page.getByTestId("project-card")).toHaveCount(5);
    await page.getByRole("button", { name: "Timeline" }).click();
    await expect(page.getByTestId("timeline-row")).toHaveCount(5);
  });

  test("a department page: goals, KPIs, people and projects", async ({ page }) => {
    await page.goto("/departments");
    await expect(page.getByTestId("department-card")).toHaveCount(3);
    await page.getByRole("link", { name: "Maintenance and reliability" }).click();
    await expect(page).toHaveURL(/\/departments\/dept-maintenance/);
    await expect(page.getByTestId("department-goals")).toContainText("Cut MTTR to 40 minutes");
    await expect(page.getByTestId("department-kpis")).toContainText("MTTR");
    await expect(page.getByTestId("department-people").getByTestId("person-row")).toHaveCount(4);
    await expect(page.getByTestId("department-projects")).toContainText("Capper jam fix");
  });

  test("1:1 prep: stuck, wins, changes and shared notes; a stranger is not found", async ({ page }) => {
    await page.goto("/team/u-leo");
    await expect(page.getByTestId("prep-stuck")).toContainText("waiting for parts");
    await expect(page.getByTestId("prep-goals")).toContainText("off track");
    await expect(page.getByTestId("prep-wins")).toContainText("Guard switch relocation");
    await expect(page.getByTestId("prep-changes")).toContainText("Check-in on MTTR");
    await page.getByRole("textbox", { name: "Notes" }).fill("Ask about the capper spare");
    await page.getByRole("button", { name: "Save notes" }).click();
    await expect(page.getByTestId("prep-notes").getByRole("status")).toHaveText("Saved");
    await page.goto("/team/u-nobody");
    await expect(page.getByText("Person not found")).toBeVisible();
  });
});
