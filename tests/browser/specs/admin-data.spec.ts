import { expect, test } from "@playwright/test";

/** Brief 303 on the mock build (synthetic sample data): export, two-person deletion, retention, trust page. */
test("export, ask for deletion and change retention on Settings > Security", async ({ page }) => {
  await page.goto("/settings/security");
  await page.getByRole("button", { name: "Request export" }).click();
  await expect(page.getByText("Ready").first()).toBeVisible();
  await expect(page.getByText(/link that works for 7 days/)).toBeVisible();

  await page.getByLabel("Photos (days)").fill("7");
  await expect(page.getByRole("alert").filter({ hasText: "Photos are kept for 30 to 3650 days" })).toBeVisible();
  await page.getByLabel("Photos (days)").fill("90");
  await page.getByRole("button", { name: "Save photo and audit retention" }).click();
  await expect(page.getByRole("list", { name: "Current photo and audit retention" })).toContainText("90 days");
});

test("the person who asked for deletion cannot approve it", async ({ page }) => {
  await page.goto("/settings/security");
  await page.getByLabel("Reason").fill("Sample pilot finished");
  await page.getByLabel("Type the company name to confirm").fill("Acme Foods (sample)");
  await page.getByRole("button", { name: "Request deletion" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Request deletion" }).click();
  await expect(page.getByText(/Nothing is deleted until a second owner or admin approves/).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve deletion" })).toHaveCount(0);
  await page.getByRole("button", { name: "Cancel deletion" }).click();
  await expect(page.getByLabel("Reason")).toBeVisible();
});

test("the trust page shows how long data is kept", async ({ page }) => {
  await page.goto("/trust");
  await expect(page.getByRole("list", { name: "Data retention" })).toContainText("Audit log");
});
