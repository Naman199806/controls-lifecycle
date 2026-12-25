import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 348, mock mode: only the chosen language is loaded. An English reader never asks for the Spanish words; a
 * Spanish reader's are asked for while the page is still being read; and after one visit the floor app opens in Spanish
 * with no signal.
 */
const ES = "/i18n/es.json";
const spanishReader = (page: Page) => page.addInitScript(() => window.localStorage.setItem("rl.locale", "es"));
/** The floor's language button offers the other language: `lang="en"` means the screen is in Spanish. */
const inSpanish = (page: Page) => page.locator('button[lang="en"]').first();

test("an English reader does not download the Spanish words", async ({ page }) => {
  const asked: string[] = [];
  page.on("request", (r) => { if (new URL(r.url()).pathname === ES) asked.push(r.url()); });
  await page.goto("/floor");
  await expect(page.locator('button[lang="es"]').first()).toBeVisible();
  await page.waitForLoadState("load");
  expect(asked).toEqual([]);
});

test("a Spanish reader's words are asked for before the page has finished being read", async ({ page }) => {
  await spanishReader(page);
  await page.goto("/floor");
  await expect(inSpanish(page)).toBeVisible();
  const [asked, parsed] = await page.evaluate((path) => [
    performance.getEntriesByType("resource").find((e) => new URL(e.name).pathname === path)?.startTime ?? -1,
    (performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming).domContentLoadedEventStart,
  ], ES);
  expect(asked).toBeGreaterThanOrEqual(0);
  expect(asked).toBeLessThan(parsed);
});

test("after one visit in English, the floor app switches to Spanish and reopens in it with no signal", async ({ page, context }) => {
  await page.goto("/floor");
  await expect.poll(() => page.evaluate(async (path) => !!(await caches.match(path)) && !!navigator.serviceWorker.controller, ES), { timeout: 20_000 }).toBe(true);
  await page.reload();                       // the worker answers it, and keeps the page and its scripts
  await expect(page.locator('button[lang="es"]').first()).toBeVisible();
  await context.setOffline(true);
  await page.locator('button[lang="es"]').first().click();
  await expect(inSpanish(page)).toBeVisible();
  await page.reload();
  await expect(inSpanish(page)).toBeVisible();
});
