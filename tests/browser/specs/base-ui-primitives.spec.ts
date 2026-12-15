import { expect, test } from "@playwright/test";

/** Brief 208: the menu and the term popover run on Base UI. Keyboard, scroll inside, Escape, focus return, phone. */
const LINE = "/lines/line-a1";

test("More menu: keyboard opens it, arrows move, Escape closes and returns focus", async ({ page }) => {
  await page.goto(LINE);
  const more = page.locator("main, header, body").first().getByRole("button", { name: "More", exact: true }).and(page.locator(":not(nav[aria-label=Phone] *)"));
  await more.focus();
  await page.keyboard.press("ArrowDown");
  const menu = page.getByRole("menu", { name: "More line sections" });
  await expect(menu).toBeVisible();
  await expect(menu.getByRole("menuitem").first()).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(menu.getByRole("menuitem").nth(1)).toBeFocused();
  await page.keyboard.press("End");
  await expect(menu.getByRole("menuitem").last()).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
  await expect(more).toBeFocused();
});

test("More menu: scrolling inside the list keeps it open; outside click closes it", async ({ page }) => {
  await page.goto(LINE);
  await page.locator("main, header, body").first().getByRole("button", { name: "More", exact: true }).and(page.locator(":not(nav[aria-label=Phone] *)")).click();
  const menu = page.getByRole("menu", { name: "More line sections" });
  await menu.hover();
  await page.mouse.wheel(0, 300);
  await expect(menu).toBeVisible();
  await page.mouse.click(5, 5);
  await expect(menu).toHaveCount(0);
});

test.describe("phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });
  test("More menu items are tap-sized and stay inside the screen", async ({ page }) => {
    await page.goto(LINE);
    await page.locator("main, header, body").first().getByRole("button", { name: "More", exact: true }).and(page.locator(":not(nav[aria-label=Phone] *)")).click();
    const menu = page.getByRole("menu", { name: "More line sections" });
    await expect(menu).toBeVisible();
    const box = (await menu.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(390);
    const item = (await menu.getByRole("menuitem").first().boundingBox())!;
    expect(item.height).toBeGreaterThanOrEqual(44);
  });
});

test("Explain term: tap opens, Escape closes", async ({ page }) => {
  await page.goto(`${LINE}/kpis`);
  const term = page.locator("button[data-explain=oee]").first();
  await term.click();
  const panel = page.locator("[data-explain-panel=oee]");
  await expect(panel).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(panel).toHaveCount(0);
});
