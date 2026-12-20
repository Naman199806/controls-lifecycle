import { expect, test } from "@playwright/test";

/**
 * Brief 291: Admin > Ops status and the public plant status page. Mock project (offline web build, sample data): the ops page
 * lists every site worst first with its freshness, buffer and clock, shows the SLOs with the error budget left and the alerts
 * firing, links from the admin nav, and has no sideways scroll at 390px. The public page says up, degraded or down and nothing else.
 */

test("ops page: sites worst first, alerts in words, SLOs with budget left", async ({ page }) => {
  await page.goto("/admin/ops");
  await expect(page.getByRole("heading", { name: "Ops status" })).toBeVisible();
  const rows = page.getByRole("table", { name: "Collector health by site" }).locator("tbody tr");
  await expect(rows).toHaveCount(3);
  await expect(rows.first()).toContainText("Sample Plant B · Line 4");
  await expect(rows.first()).toContainText("Down");
  await expect(rows.nth(1)).toContainText("Degraded");
  await expect(rows.nth(1)).toContainText("+3.1 s");
  await expect(rows.nth(2)).toContainText("Up");
  const alerts = page.getByRole("list", { name: "Alerts firing" });
  await expect(alerts).toContainText("Site silent");
  await expect(alerts).toContainText("Buffer filling");
  await expect(alerts).toContainText("Clock drift");
  await expect(page.getByText("API availability, 7 days")).toBeVisible();
  await expect(page.getByText("error budget 74% left")).toBeVisible();
  await expect(page.getByRole("table", { name: "Errors per route" })).toContainText("/lines/{line_id}/trends");
  const text = await page.locator("main").innerText();
  expect(text).not.toMatch(/@[a-z0-9-]+\.[a-z]{2,}|password|token=/i);
});

test("the admin nav links to it, and each site links to its public status page", async ({ page }) => {
  await page.goto("/admin/pilots");
  await page.getByRole("navigation", { name: "Admin" }).getByRole("link", { name: "Ops status" }).click();
  await expect(page).toHaveURL(/\/admin\/ops$/);
  await expect(page.getByRole("link", { name: "Ops status" })).toHaveAttribute("aria-current", "page");
  await page.getByRole("link", { name: "Public status page" }).first().click();
  await expect(page).toHaveURL(/\/trust\/status\/t-b$/);
});

test("public status page: one word and a sentence, no site names or numbers", async ({ page }) => {
  await page.goto("/trust/status/t-a");
  await expect(page.getByRole("heading", { name: "Live data status" })).toBeVisible();
  await expect(page.getByRole("status")).toContainText("Up");
  await expect(page.getByRole("status")).toContainText("Live data is flowing normally.");
  const text = await page.locator("main").first().innerText();
  expect(text).not.toMatch(/Line \d|Sample Plant|buffer|version|\d+ ?%/i);
  await page.goto("/trust/status/down");
  await expect(page.getByRole("status")).toContainText("Down");
  await page.goto("/trust/status/degraded");
  await expect(page.getByRole("status")).toContainText("Degraded");
});

test("390px: no sideways scroll on either page", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const path of ["/admin/ops", "/trust/status/t-a"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
    const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(over, path).toBeLessThanOrEqual(1);
  }
});
