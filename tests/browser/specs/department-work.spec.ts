import { expect, test, type Page } from "@playwright/test";

/** Brief 227: one queue per new department, the engineering change flow and the 3-tap idea (mock mode). */
const open = async (page: Page, key: string, heading: string) => {
  await page.goto(`/departments/${key}/work`);
  await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
};
const rows = (page: Page) => page.getByTestId("department-row").filter({ visible: true });

test("process engineering: an engineering change is approved by quality and production, not by its requester", async ({ page }) => {
  await open(page, "process_engineering", "Process engineering");
  const sample = rows(page).filter({ hasText: "Add a guide rail" });
  await sample.getByRole("button", { name: "Approve for Quality" }).click();
  await sample.getByRole("button", { name: "Approve for Production" }).click();
  await expect(sample.getByText("Approval: approved")).toBeVisible();

  await page.getByRole("button", { name: "New: Engineering change request" }).click();
  await page.getByLabel("What changes").fill("Widen the reject chute");
  await page.getByLabel("Why", { exact: true }).fill("Rejects jam");
  await page.getByLabel("Affected machines and SOPs").fill("Checkweigher");
  await page.getByRole("button", { name: "Send request" }).click();
  const mine = rows(page).filter({ hasText: "Widen the reject chute" });
  await mine.getByRole("button", { name: "Approve for Quality" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "another person decides it" })).toBeVisible();
  await expect(mine.getByText("Approval: pending")).toBeVisible();
});

test("continuous improvement: a 3-tap idea lands in the queue with its author", async ({ page }) => {
  await page.goto("/departments/continuous_improvement/work/idea");
  await page.getByRole("button", { name: "Safety" }).click();
  await page.getByRole("button", { name: "Somewhere else" }).click();
  await page.getByRole("button", { name: "Send idea" }).click();
  await expect(page.getByText("Idea sent")).toBeVisible();
  await page.getByRole("link", { name: "See the ideas" }).click();
  await expect(rows(page).filter({ hasText: "Safety idea" })).toBeVisible();
});

test("NPI: the launch issue shows its SLA breaches and a PPAP item can be added", async ({ page }) => {
  await open(page, "npi", "NPI / launch");
  await expect(rows(page).filter({ hasText: "Label skew" }).getByText("Past SLA ×2")).toBeVisible();
  await page.getByRole("button", { name: "New: PPAP item" }).click();
  await page.getByLabel("PPAP element").fill("Control plan");
  await page.getByLabel("Due", { exact: true }).fill("2030-01-31");
  await page.getByRole("button", { name: "Send request" }).click();
  await expect(rows(page).filter({ hasText: "Control plan" })).toBeVisible();
});

test("plant leadership: a ticket that breached twice is escalated", async ({ page }) => {
  await open(page, "npi", "NPI / launch");                       // seeds the sample requests
  await expect(rows(page).filter({ hasText: "Label skew" })).toBeVisible();
  await open(page, "plant_leadership", "Plant leadership");
  await expect(rows(page).filter({ hasText: "breached its SLA twice" }).first()).toBeVisible();
});

test("quality: a stop tagged to quality counts its minutes", async ({ page }) => {
  await open(page, "quality", "Quality");
  await page.getByRole("list", { name: "Recent stops" }).getByRole("listitem").filter({ hasText: "Cap torque" }).getByRole("button", { name: "Caused by us" }).click();
  await expect(page.getByText("18 minutes tagged here")).toBeVisible();
});

test("Back from the ticket list returns to the queue, not to a 404 box", async ({ page }) => {
  for (const [key, heading] of [["npi", "NPI / launch"], ["continuous_improvement", "Continuous improvement"]] as const) {
    await open(page, key, heading);
    await page.getByRole("main").first().getByRole("link", { name: "All tickets" }).click();
    await expect(page).toHaveURL(/\/tickets$/);
    // Stay until the list is drawn and quiet, as a person would: the bug only showed once the page left behind re-rendered.
    await expect(page.getByRole("main").filter({ visible: true }).first().getByRole("link", { name: /#?\d|Label skew/ }).first()).toBeVisible();
    await page.waitForLoadState("networkidle");
    await page.goBack();
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
    await expect(page.getByText(/NEXT_HTTP_ERROR_FALLBACK|404/)).toHaveCount(0);
  }
});
