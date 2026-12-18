import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 261: bulk without pain. Mock project (offline web build, synthetic data).
 * Several fields on several tickets with a preview and one Undo; PM interval and owner in bulk; machine criticality;
 * copy a PM plan to another line with a diff; paste rows from Excel, mapped and checked before anything is stored.
 */

const rows = (page: Page) => page.getByTestId("ticket-row");
const row = (page: Page, number: string) => rows(page).filter({ hasText: number });

async function as(page: Page) {
  await page.addInitScript(() => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem("cl.persona.v1", JSON.stringify({ persona: "maintenance", home_line_id: "line-a1" }));
    window.localStorage.setItem("rl.access.viewer", JSON.stringify({ department: "maintenance", level: "lead", admin: true }));
    window.sessionStorage.setItem("cl.test.seeded", "1");
  });
}
const dialog = (page: Page) => page.getByRole("dialog");

test.describe("tickets", () => {
  test("change priority and due date of several tickets: preview first, one Undo takes it back", async ({ page }) => {
    await as(page);
    await page.goto("/tickets");
    await page.getByRole("checkbox", { name: "Select #1003" }).check();
    await page.getByRole("checkbox", { name: "Select #1005" }).check();
    await page.getByRole("button", { name: "Change several things…" }).click();

    const d = dialog(page);
    await d.getByLabel("Change priority").check();
    await d.getByLabel("Priority", { exact: true }).selectOption({ label: "Urgent" });
    await d.getByLabel("Change due date").check();
    await d.getByLabel("Due date", { exact: true }).fill("2027-03-01");
    await d.getByRole("button", { name: "Preview changes" }).click();

    await expect(d.getByTestId("bulk-preview-summary")).toContainText("will change");
    const preview = d.getByTestId("bulk-preview-row");
    expect(await preview.count()).toBeGreaterThan(0);
    await expect(preview.first()).toContainText("Urgent");
    await expect(row(page, "#1003")).not.toContainText("1 Mar");            // nothing is saved yet

    const before = await row(page, "#1003").innerText();
    await d.getByRole("button", { name: /^Apply to/ }).click();
    await expect(dialog(page)).toHaveCount(0);
    await expect(row(page, "#1003")).toContainText(/1 Mar|2027/);
    await page.getByRole("status").filter({ hasText: /Changed/ }).getByRole("button", { name: "Undo" }).click();
    await expect(row(page, "#1003")).not.toContainText(/1 Mar 2027/);
    expect(await row(page, "#1003").innerText()).toContain(before.split("\n")[0]);
  });
});

test.describe("PM tasks", () => {
  test("change the interval of several PM tasks with a preview, then Undo", async ({ page }) => {
    await as(page);
    await page.goto("/machines/mach-filler/pm?view=tasks");
    const table = page.getByTestId("dt-pm-tasks");
    await expect(table.getByTestId("dt-row").first()).toBeVisible();
    await table.getByRole("checkbox", { name: /^Select/ }).nth(0).check();
    await table.getByRole("checkbox", { name: /^Select/ }).nth(1).check();
    await page.getByRole("button", { name: "Change interval or owner…" }).click();
    const d = dialog(page);
    await d.getByLabel("Change interval (days)").check();
    await d.getByLabel("Interval (days)", { exact: true }).fill("45");
    await d.getByRole("button", { name: "Preview changes" }).click();
    await expect(d.getByTestId("bulk-preview-row").first()).toContainText("45");
    await d.getByRole("button", { name: /^Apply to/ }).click();
    await expect(table).toContainText("every 45 d");
    await page.getByRole("status").getByRole("button", { name: "Undo" }).click();
    await expect(table).not.toContainText("every 45 d");
  });

  test("paste rows from Excel: map the columns, see the check per row, nothing stored until Import", async ({ page }) => {
    await as(page);
    await page.goto("/machines/mach-filler/pm?view=tasks");
    await page.getByRole("button", { name: "Paste from Excel" }).click();
    const d = dialog(page);
    await d.getByLabel("Rows from Excel").fill("Machine\tTask\tEvery (days)\nCap press\tCheck guard switch\t30\nCap press\tCheck air filter\tabc");
    await expect(d.getByTestId("paste-count")).toContainText("2");
    await expect(d.getByTestId("paste-preview").locator("tr[data-problem=true]")).toHaveCount(1);
    await d.getByRole("button", { name: "Check the rows" }).click();
    await expect(d.getByTestId("paste-rejected")).toContainText("Row 2");
    await expect(d.getByTestId("paste-result-summary")).toContainText("1 will be added");
  });

  test("copy the plan to another line: the diff is shown before anything is copied", async ({ page }) => {
    await as(page);
    await page.goto("/machines/mach-filler/pm?view=tasks");
    await page.getByRole("button", { name: "Copy plan to another line…" }).click();
    const d = dialog(page);
    await d.getByLabel("Copy to").selectOption({ index: 1 });
    await d.getByRole("button", { name: "Compare" }).click();
    await expect(d.getByTestId("copy-summary")).toBeVisible();
    expect(await d.getByTestId("copy-item").count()).toBeGreaterThan(0);
    await expect(d.getByRole("button", { name: /^Copy \d+/ })).toBeVisible();
  });
});

test.describe("machines and spares", () => {
  test("set the criticality of several machines at once", async ({ page }) => {
    await as(page);
    await page.goto("/machines");
    const table = page.getByTestId("dt-machines");
    await expect(table.getByTestId("dt-row").first()).toBeVisible();
    await table.getByRole("checkbox", { name: /^Select/ }).nth(0).check();
    await table.getByRole("checkbox", { name: /^Select/ }).nth(1).check();
    await page.getByRole("button", { name: "Change criticality…" }).click();
    const d = dialog(page);
    await d.getByLabel("Change criticality").check();
    await d.getByLabel("Criticality", { exact: true }).selectOption({ index: 5 });
    await d.getByRole("button", { name: "Preview changes" }).click();
    await expect(d.getByTestId("bulk-preview-summary")).toBeVisible();
  });

  test("spares: paste stock from Excel shows the mapping first", async ({ page }) => {
    await as(page);
    await page.goto("/spares?plant=plant-akron");
    await page.getByRole("button", { name: "Paste stock from Excel" }).click();
    const d = dialog(page);
    await d.getByLabel("Rows from Excel").fill("Catalog number\tQty on hand\n1756-L73\t2\n1756-IB16\t-1");
    await expect(d.getByTestId("paste-preview")).toBeVisible();
    await expect(d.getByTestId("paste-count")).toContainText("2");
  });
});
