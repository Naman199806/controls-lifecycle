import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 309: the machine card, mock project (offline web build, sample data). It opens on hover, click or tap and by
 * keyboard, sits beside the machine without covering it, loads the slow sections in a second step, says where each
 * section came from and how old it is, links to the machine page, and fits at 390 px.
 * Role trimming is the server's job (services/api/tests/test_machine_summary_routes.py).
 */
const trigger = (page: Page) => page.getByRole("button", { name: "Machine card: Filler PLC cell" }).first();
const card = (page: Page) => page.locator('[data-machine-card="mach-filler"]');
const row = (page: Page) => page.locator("#plant-machine-mach-filler").first();

async function expectNotCovered(page: Page) {
  const [c, m] = [await card(page).boundingBox(), await row(page).boundingBox()];
  expect(c && m).toBeTruthy();
  const overlap = c!.x < m!.x + m!.width && m!.x < c!.x + c!.width && c!.y < m!.y + m!.height && m!.y < c!.y + c!.height;
  expect(overlap, `card ${JSON.stringify(c)} covers machine ${JSON.stringify(m)}`).toBe(false);
  const view = page.viewportSize()!;
  expect(c!.x).toBeGreaterThanOrEqual(0);
  expect(c!.x + c!.width).toBeLessThanOrEqual(view.width);
  expect(c!.y + c!.height).toBeLessThanOrEqual(view.height);
}

test.describe("machine card @ 1440", () => {
  test("opens on hover, beside the machine, with every section, its source and its age", async ({ page }) => {
    await page.goto("/plants");
    await trigger(page).hover();
    await expect(card(page)).toBeVisible();
    await expect(card(page).getByRole("region", { name: "Current stop" })).toContainText("Infeed jam");
    await expect(card(page).getByRole("region", { name: "What to do" })).toContainText("infeed starwheel");
    await expect(card(page).getByRole("region", { name: "Top losses, last 7 days" })).toContainText("142 min");
    await expect(card(page).getByRole("region", { name: "Critical spares" })).toContainText("below min");
    await expect(card(page).getByRole("region", { name: "Live", exact: true })).toContainText("PLC tags and production counts · just now");
    await expect(card(page)).toContainText("Sample data");
    await expectNotCovered(page);
  });

  test("keyboard: Enter opens it, Escape closes it, and it links to the machine page", async ({ page }) => {
    await page.goto("/plants");
    await trigger(page).focus();
    await page.keyboard.press("Enter");
    await expect(card(page)).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(card(page)).toBeHidden();
    await page.keyboard.press("Enter");
    await card(page).getByRole("link", { name: "Filler PLC cell" }).click();
    await expect(page).toHaveURL(/\/machines\/mach-filler$/);
  });
});

test.describe("machine card @ 390 touch", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test("opens on tap, fits the screen and does not cover the machine", async ({ page }) => {
    await page.goto("/plants");
    await trigger(page).scrollIntoViewIfNeeded();
    await trigger(page).tap();
    await expect(card(page)).toBeVisible();
    await expect(card(page).getByRole("region", { name: "Current stop" })).toBeVisible();
    await expectNotCovered(page);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  });
});
