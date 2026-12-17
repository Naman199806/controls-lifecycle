import { expect, test, type Page } from "@playwright/test";

/** Brief 223: Settings > Org. Mock project (offline web build, labelled sample company). The tree, moving someone with
 *  their reports, the CSV preview and Org health. */

async function open(page: Page) {
  await page.goto("/settings/org");
  await expect(page.getByRole("heading", { name: "Org chart" })).toBeVisible();
  await page.getByRole("tab", { name: "Tree" }).click();                      // the chart is the default (247); the tree stays
  await expect(page.getByRole("tree", { name: "Reporting lines" })).toBeVisible();
}

const item = (page: Page, id: string) => page.locator(`li[role="treeitem"]:has(> [data-position="${id}"])`);

test("the tree shows who reports to whom, and dragging a manager takes their people along", async ({ page }) => {
  await open(page);
  await expect(item(page, "p-maint.akron").locator('[data-position="p-tech.one"]')).toBeVisible();
  await page.locator('[data-position="p-maint.akron"]').dragTo(page.locator('[data-position="p-prod.akron"]'));
  await expect(page.getByRole("status").filter({ hasText: "Moved" })).toBeVisible();
  await expect(item(page, "p-prod.akron").locator('[data-position="p-maint.akron"]')).toBeVisible();
  await expect(item(page, "p-maint.akron").locator('[data-position="p-tech.one"]')).toBeVisible();
});

test("the editor shows dotted lines and offers no manager that would make a loop", async ({ page }) => {
  await open(page);
  await page.locator('[data-position="p-tech.one"]').getByRole("button", { name: /^Devon Price/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("Filler line 1");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await page.locator('[data-position="p-maint.akron"]').getByRole("button", { name: /^Morgan Diaz/ }).click();
  await expect(page.getByRole("dialog").getByLabel("Reports to").locator('option[value="p-tech.one"]')).toHaveCount(0);
});

test("a CSV is previewed with its errors before anything is applied", async ({ page }) => {
  await open(page);
  await page.getByRole("tab", { name: "Import CSV" }).click();
  const rows = page.getByLabel("CSV rows");
  const head = "email,title,department,plant,manager_email,dotted_line\n";
  await rows.fill(`${head}new@sample.example,Technician,finance,Akron,maint.akron@sample.example,\n`);
  await page.getByRole("button", { name: "Preview" }).click();
  await expect(page.getByTestId("import-preview")).toContainText("Unknown department 'finance'");
  await expect(page.getByRole("button", { name: "Apply import" })).toBeDisabled();
  await rows.fill(`${head}new@sample.example,Technician,maintenance,Akron,maint.akron@sample.example,line:Filler line 1\n`);
  await page.getByRole("button", { name: "Preview" }).click();
  await page.getByRole("button", { name: "Apply import" }).click();
  await expect(page.getByRole("status").filter({ hasText: "1 added" })).toBeVisible();
});

test("org health lists the gaps", async ({ page }) => {
  await open(page);
  await page.getByRole("tab", { name: "Org health" }).click();
  await expect(page.getByRole("heading", { name: /Lines with no owner/ })).toContainText("1");
  await expect(page.getByText("Extruder 2")).toBeVisible();
  await expect(page.getByText("Supplier quality engineer")).toBeVisible();
});
