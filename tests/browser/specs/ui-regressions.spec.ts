import { expect, test } from "@playwright/test";

/** Bugs found clicking through the demo (11 Dec 2026): each one stays fixed. */
test.describe("UI regressions", () => {
  test("the sidebar comes back after the floor app and Back", async ({ page }) => {
    await page.goto("/lines/line-a1");
    const side = page.locator("[data-shell-chrome] nav").first();
    await expect(side).toBeVisible();
    await side.getByRole("button", { name: /^More tools/ }).click();   // brief 221: Floor view sits under More tools
    await side.locator("a[href='/floor']").first().click();
    await expect(page).toHaveURL(/\/floor$/);
    await page.goBack();
    await expect(page).toHaveURL(/\/lines\/line-a1$/);
    await expect(side).toBeVisible();
  });

  test("scrolling inside the More menu keeps it open", async ({ page }) => {
    await page.goto("/lines/line-a1");
    await page.locator("main button[aria-haspopup]").filter({ hasText: "More" }).first().click();
    const menu = page.getByRole("menu");
    await expect(menu).toBeVisible();
    await menu.hover();
    await page.mouse.wheel(0, 300);
    await expect(menu).toBeVisible();
  });

  test("a pilot opens an earlier week; weeks not started are disabled", async ({ page }) => {
    await page.goto("/admin/pilots/0190a1b2-0000-7000-8000-000000000003");
    await page.getByRole("button", { name: "Week 1" }).click();
    await expect(page.getByText(/Week 1 of 5/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Week 3" })).toBeDisabled();
  });

  test("starting a migration opens the project, and it survives a reload", async ({ page }) => {
    await page.goto("/migrate");
    await page.locator("button, [role=radio], label").filter({ hasText: "Hardware lists and logic" }).first().click();
    await page.getByRole("button", { name: "Start project" }).click();
    await expect(page).toHaveURL(/\/migrate\/mig-new-/);
    // the project page itself, not the old page under a new URL
    await expect(page.getByRole("button", { name: /Starting/ })).toHaveCount(0);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("PLC, robot and HMI projects");
    await page.reload();
    await expect(page.locator("main")).not.toContainText("not found");
  });
});
