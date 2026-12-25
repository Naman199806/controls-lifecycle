import { expect, test, type Page } from "@playwright/test";
import { describe, runAxe, settle, THEMES, useTheme, WIDTHS, type Theme } from "../audit/a11y";
import { seedUrls } from "../audit/routes";
import { HAS_3D, NO_3D, open3d } from "../fixtures/line-3d";

/**
 * Brief 315: the a11y crawl covers the line map. The crawl (a11y-crawl.spec.ts) visits each route as it loads; this
 * holds it to the map route being seeded, and runs axe on the states a crawl never reaches: the machine card open, the
 * floor TV, a 60-machine line and, once brief 312 is in, the 3D view.
 */
const MAP = "/lines/line-a1/map";
const card = '[data-machine-card="mach-filler"]';

async function clean(page: Page, theme: Theme, width: number): Promise<void> {
  await settle(page);
  const found = (await runAxe(page, theme, width)).map(describe);
  expect(found, found.join("\n")).toEqual([]);
}

async function openCard(page: Page): Promise<void> {
  // The label on the picture and, on a phone, the list below both offer it.
  await page.getByRole("button", { name: "Machine card: Filler PLC cell" }).first().focus();
  await page.keyboard.press("Enter");
  await expect(page.locator(card).getByRole("region", { name: "Current stop" })).toBeVisible();
}

test("the a11y crawl seeds the line map (and the 3D view once it exists)", () => {
  expect(seedUrls(false)).toContain(MAP);
  if (HAS_3D) expect(seedUrls(false)).toContain("/lines/line-a1/3d");
});

for (const width of WIDTHS) {
  for (const theme of THEMES) {
    test.describe(`${width}px, ${theme}`, () => {
      test.use({ viewport: { width, height: width < 600 ? 844 : 900 }, hasTouch: width < 600 });
      test.beforeEach(({ page }) => useTheme(page, theme));

      test("axe: the map with a machine card open", async ({ page }) => {
        await page.goto(MAP);
        await openCard(page);
        await clean(page, theme, width);
      });

      test("axe: the floor TV", async ({ page }) => {
        await page.goto(`${MAP}?kiosk=1`);
        await expect(page.locator("[data-machine]").first()).toBeVisible();
        await clean(page, theme, width);
      });

      test("axe: a 60-machine line", async ({ page }) => {
        await page.goto(`${MAP}?sample=60`);
        // Every machine is in the strip at any width; a phone gets no drawing (brief 340).
        await expect(page.locator("[data-strip] [data-tick]")).toHaveCount(60);
        await clean(page, theme, width);
      });

      test("axe: the 3D view with a machine card open", async ({ page }) => {
        test.skip(!HAS_3D, NO_3D);
        await open3d(page, "/lines/line-a1/3d");
        await openCard(page);
        await clean(page, theme, width);
      });
    });
  }
}
