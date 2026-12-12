import { expect, test } from "@playwright/test";

/** Every number explains itself (brief 174), mock mode: a KPI term opens its explanation on keyboard focus and on
 *  click, names the window, and closes on Escape. Two terms are opened in turn. */
test("KPI terms open a plain explanation on focus and click", async ({ page }) => {
  await page.goto("/lines/line-a1/kpis");
  const oee = page.locator("button[data-explain=oee]").first();
  await expect(oee).toBeVisible();
  await oee.focus();
  const panel = page.locator("[data-explain-panel=oee]");
  await expect(panel).toContainText("Availability × performance × quality");
  await expect(panel).toContainText("rules.kpi");
  await expect(oee).toHaveAttribute("aria-describedby", /.+/);
  await page.keyboard.press("Escape");
  await expect(panel).toHaveCount(0);

  const avail = page.locator("button[data-explain=availability]").first();
  await avail.click();
  await expect(page.locator("[data-explain-panel=availability]")).toContainText("planned running time");
  // The card also says which days the number covers.
  await expect(page.getByText(/OEE · \w+ \d+ – \w+ \d+/).first()).toBeVisible();
});
