import { expect, test } from "@playwright/test";

/** Brief 191: help where you are stuck. Mock project (the name ends in `demo.spec.ts`). */

test.describe("Help panel", () => {
  test.beforeEach(({}, info) => { test.skip(info.project.name === "stack", "Written for the mock build."); });

  test("? opens help on Work orders: purpose, three steps, terms, ask link; Esc closes", async ({ page }) => {
    await page.goto("/work-orders");
    const button = page.getByTestId("help-button").filter({ visible: true });
    await button.click();
    const panel = page.getByRole("dialog", { name: /Help: Work orders/ });
    await expect(panel).toBeVisible();
    await expect(panel.getByTestId("help-purpose")).not.toBeEmpty();
    await expect(panel.getByTestId("help-step")).toHaveCount(3);
    await expect(panel.locator("[data-explain]").first()).toBeVisible();
    await expect(panel.getByTestId("help-ask")).toHaveAttribute("href", /^mailto:.+\?subject=/);
    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden();
    await expect(button).toBeFocused();
  });

  test("the ? key opens help on Reports and Esc closes it", async ({ page }) => {
    await page.goto("/reports");
    await page.locator("h1").first().waitFor();
    const panel = page.getByRole("dialog", { name: /Help: Reports/ });
    // Keep pressing until hydration has attached the key handler.
    await expect(async () => { if (!(await panel.isVisible())) await page.keyboard.press("?"); await expect(panel).toBeVisible({ timeout: 1000 }); }).toPass();
    await expect(page.getByRole("dialog", { name: "Keyboard shortcuts" })).toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden();
  });

  test("Ctrl K finds help under Help and opens the panel on that page", async ({ page }) => {
    await page.goto("/");
    await page.keyboard.press("Control+k");
    const box = page.getByRole("combobox", { name: /Search machines/ });
    await expect(box).toBeFocused();
    await box.fill("help spares");
    const result = page.getByRole("listbox", { name: "Search results" }).getByRole("option").filter({ hasText: "Help: Spares" }).first();
    await expect(result).toBeVisible();
    await result.click();
    await expect(page).toHaveURL(/\/spares/);
    await expect(page.getByRole("dialog", { name: /Help: Spares/ })).toBeVisible();
  });
});
