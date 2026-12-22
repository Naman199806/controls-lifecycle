import { expect, test } from "@playwright/test";

/**
 * Brief 306: Admin, Pilot command. Mock project (offline web build) at 1280: the list shows the pilot that needs
 * attention first; its page shows risks with where to act, the go / no-go checklist, use by role (never by person),
 * value against the baseline, support, and a weekly note we can edit and copy. Sample data only.
 */
test.use({ viewport: { width: 1280, height: 900 } });

const SOUTH = "0190a1b2-0000-7000-8000-000000000002";

test("from the admin nav to the pilot that needs attention", async ({ page }) => {
  await page.goto("/admin/pilots");
  await page.getByRole("navigation", { name: "Admin" }).getByRole("link", { name: "Pilot command" }).click();
  await expect(page.getByRole("heading", { name: "Pilot command" })).toBeVisible();
  await page.getByRole("link", { name: "Open Plant South, Bottling line 1" }).click();
  await expect(page).toHaveURL(new RegExp(`/admin/pilot-command/${SOUTH}$`));
  await expect(page.getByRole("heading", { name: "Plant South · Bottling line 1" })).toBeVisible();
});

test("one page: risks, go or no-go, health, adoption, value and support", async ({ page }) => {
  await page.goto(`/admin/pilot-command/${SOUTH}`);
  const risks = page.getByRole("list", { name: "Risks" }).getByRole("listitem");
  await expect(risks).toHaveCount(4);
  await expect(risks.first().getByRole("link", { name: "Check the collector and connections" })).toHaveAttribute("href", "/admin/health");
  await expect(page.getByRole("list", { name: "Go or no-go checklist" }).getByRole("listitem")).toHaveCount(6);
  await expect(page.getByRole("region", { name: "Data health" })).toContainText("Stale");
  await expect(page.getByRole("table", { name: "Active people by role" })).toContainText("0 of 4");
  await expect(page.getByRole("table", { name: "KPIs, baseline and now" })).toContainText("Mean time to repair");
  await expect(page.getByRole("region", { name: "Support" })).toContainText("Waiting for our reply");
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(over).toBeLessThanOrEqual(1);
});

test("the weekly note is a draft we edit and copy", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto(`/admin/pilot-command/${SOUTH}`);
  const note = page.getByRole("textbox", { name: "Note" });
  await expect(note).toHaveValue(/Maintenance: 0 of 4 active/);
  await note.fill("Edited by us.");
  await page.getByRole("button", { name: "Copy note" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Copied" })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain("Edited by us.");
});
