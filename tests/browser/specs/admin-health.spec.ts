import { expect, test } from "@playwright/test";

/**
 * Brief 279: Admin > Health checks. Mock project (offline web build): the page shows the sample plants worst first,
 * says why each is bad in one line, lists the synthetic run and the error group with its request id, links from the
 * admin nav, and has no sideways scroll at 390px. No secret or e-mail address appears on the page.
 */

test("health page: plants worst first, reasons in words, errors with a request id", async ({ page }) => {
  await page.goto("/admin/health");
  await expect(page.getByRole("heading", { name: "Health checks" })).toBeVisible();
  const rows = page.getByRole("table", { name: "Health by tenant" }).locator("tbody tr");
  await expect(rows).toHaveCount(2);
  await expect(rows.first()).toContainText("Sample Plant B");
  await expect(rows.first()).toContainText("Act now");
  await expect(rows.first()).toContainText("Collector offline");
  await expect(rows.first()).toContainText("connections down");
  await expect(rows.first()).toContainText("Retention is behind: oldest raw reading is 41 days old; the setting is 30 days.");
  await expect(rows.first()).toContainText("12 rows in the default partition");
  await expect(rows.nth(1)).toContainText("29 of 30 days");
  await expect(rows.nth(1)).toContainText("Healthy");
  await expect(page.getByText("Last run", { exact: false })).toContainText("all passed");
  const errors = page.getByRole("table", { name: "Error groups" });
  await expect(errors).toContainText("TypeError");
  await expect(errors).toContainText("/lines/:id/trends");
  await expect(errors).toContainText("0198f2a4-7c3e-7b1a-8f00-1234567890ab");
  const text = await page.locator("main").innerText();
  expect(text).not.toMatch(/@[a-z0-9-]+\.[a-z]{2,}|password|token=/i);
});

test("the admin nav links to it", async ({ page }) => {
  await page.goto("/admin/pilots");
  await page.getByRole("navigation", { name: "Admin" }).getByRole("link", { name: "Health checks" }).click();
  await expect(page).toHaveURL(/\/admin\/health$/);
  await expect(page.getByRole("link", { name: "Health checks" })).toHaveAttribute("aria-current", "page");
});

test("390px: no sideways scroll", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/admin/health");
  await expect(page.getByRole("heading", { name: "Health checks" })).toBeVisible();
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(over).toBeLessThanOrEqual(1);
});
