import { expect, test } from "@playwright/test";

/**
 * Brief 302: Admin > Collectors. Mock project (offline web build, sample data): every collector with its version, ring, last
 * heartbeat and pending config; a config change makes a new version that can be reverted; diagnostics are one button; a
 * release that rolled back reads as rolled back; no sideways scroll at 390px.
 */

test("fleet list, linked from the admin nav", async ({ page }) => {
  await page.goto("/admin/ops");
  await page.getByRole("navigation", { name: "Admin" }).getByRole("link", { name: "Collectors" }).click();
  await expect(page).toHaveURL(/\/admin\/collectors$/);
  await expect(page.getByRole("heading", { name: "Collectors", level: 1 })).toBeVisible();
  await expect(page.getByRole("contentinfo").getByText("Sample data")).toBeVisible();
  const rows = page.getByRole("table", { name: "Collectors" }).locator("tbody tr");
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(0)).toContainText("Canary");
  await expect(rows.nth(1)).toContainText("1.3.1 rolled back");
  await expect(rows.nth(2)).toContainText("Silent");
  await expect(rows.nth(2)).toContainText("Waiting for v3");
  await expect(rows.nth(2)).toContainText("1.3.1 refused");
  await expect(rows.nth(2)).toContainText("not signed with our key");
  await expect(page.getByRole("list", { name: "Releases" })).toContainText("Halted");
});

test("send a config, revert it, ask for diagnostics", async ({ page }) => {
  await page.goto("/admin/collectors");
  await page.getByRole("button", { name: "Manage Line 2" }).click();
  const panel = page.getByRole("region", { name: "Line 2 collector" });
  const editor = panel.getByRole("textbox", { name: /^Config \(tag map/ });
  await editor.fill("{ not json");
  await panel.getByRole("button", { name: "Send to collector" }).click();
  await expect(panel.getByRole("alert")).toContainText("not valid JSON");
  await editor.fill('{ "read": { "period_ms": 500 } }');
  await panel.getByRole("textbox", { name: "What changed and why" }).fill("Read twice a second");
  await panel.getByRole("button", { name: "Send to collector" }).click();
  const versions = panel.getByRole("list", { name: "Config versions" });
  await expect(versions).toContainText("Read twice a second");
  await expect(page.getByRole("table", { name: "Collectors" }).locator("tbody tr").nth(1)).toContainText("Waiting for v3");

  await panel.getByRole("button", { name: "Revert to v1" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Revert" }).click();
  await expect(versions).toContainText("Revert to version 1");

  await panel.getByRole("button", { name: "Request diagnostics" }).click();
  await expect(panel.getByRole("list", { name: "Diagnostics bundles" })).toContainText("Waiting for the collector");
});

test("no sideways scroll on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/admin/collectors");
  await page.getByRole("button", { name: "Manage Line 1" }).click();
  await expect(page.getByRole("region", { name: "Line 1 collector" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
});

test("pause one collector's updates, or a whole release", async ({ page }) => {
  await page.goto("/admin/collectors");
  const row = page.getByRole("table", { name: "Collectors" }).locator("tbody tr").nth(1);
  await expect(row).toContainText("Waiting to install 1.4.0");
  await page.getByRole("button", { name: "Manage Line 2" }).click();
  const panel = page.getByRole("region", { name: "Line 2 collector" });
  await panel.getByRole("button", { name: "Pause updates" }).click();
  await expect(row).toContainText("Updates paused");
  await panel.getByRole("button", { name: "Resume updates" }).click();
  await expect(row).toContainText("Waiting to install 1.4.0");

  const releases = page.getByRole("list", { name: "Releases" });
  await releases.getByRole("button", { name: "Pause 1.4.0" }).click();
  await expect(releases).toContainText("Paused: not offered");
  await releases.getByRole("button", { name: "Resume 1.4.0" }).click();
  await expect(releases).not.toContainText("Paused: not offered");
});
