import { expect, test, type Page } from "@playwright/test";

/** Brief 376, mock mode (SAMPLE data): a page that reads the raw values says when they were removed and what the
 *  setting is, and says nothing when none were. SCREENSHOTS=1 also writes docs/pictures/376. The removal itself is
 *  tested on a real database in tests/e2e/test_zz_live_retention.py. */
const SAID = { en: "the raw values before", es: "los valores sin procesar anteriores al" };
const PAGES = [
  { name: "changeovers", path: "/lines/line-a1/changeovers" },
  { name: "data-health", path: "/lines/line-a1/data-health" },
  { name: "connection", path: "/settings/integrations/connections?id=conn-1" },
];

const note = (page: Page) => page.locator("[data-raw-removed]").filter({ visible: true }).first();

async function shot(page: Page, name: string, width: number) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), name).toBe(true);
  if (process.env.SCREENSHOTS !== "1") return;
  await page.addStyleTag({ content: "nextjs-portal{display:none}" });
  await page.mouse.move(0, 0);
  await page.screenshot({ path: `../../docs/pictures/376/${name}-${width}.jpg`, type: "jpeg", quality: 60, fullPage: width > 390 });
}

for (const locale of ["en", "es"] as const) {
  for (const width of [390, 768, 1440]) {
    test(`${locale} at ${width}: removed raw values are said, with the date and the setting`, async ({ page }) => {
      test.setTimeout(90_000);
      await page.addInitScript((l) => {
        window.localStorage.setItem("rl.locale", l);
        window.localStorage.setItem("rl.sample.rawRemoved", "1");
      }, locale);
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      for (const p of PAGES) {
        await page.goto(p.path);
        await expect(note(page), p.name).toContainText(SAID[locale]);
        await note(page).scrollIntoViewIfNeeded();
        await shot(page, `${p.name}-${locale}`, width);
      }
      await page.goto("/settings/security");
      const raw = page.getByLabel("Raw readings (days)");
      await expect(raw).toBeVisible();
      await expect(page.getByText("Live connections too")).toBeVisible();
      await raw.scrollIntoViewIfNeeded();
      await shot(page, `retention-${locale}`, width);
    });
  }
}

test("nothing removed, nothing said", async ({ page }) => {
  await page.goto("/lines/line-a1/data-health");
  await expect(page.locator("[data-answer]").filter({ visible: true }).first()).toBeVisible();
  await expect(page.locator("[data-raw-removed]")).toHaveCount(0);
});

test("a replayed shift says it too", async ({ page }) => {
  test.setTimeout(90_000);
  await page.addInitScript(() => window.localStorage.setItem("rl.sample.rawRemoved", "1"));
  await page.goto("/lines/line-a1/3d?sample=30");
  await page.getByRole("button", { name: "Replay a shift" }).click();
  // a device that is likely to be slow starts in 2D, which draws no belts and so needs no note
  const anyway = page.getByRole("button", { name: "Show 3D anyway" });
  await expect(anyway.or(page.locator("[data-motion-panel]")).first()).toBeVisible({ timeout: 30_000 });
  if (await anyway.isVisible()) await anyway.click();
  await expect(note(page)).toContainText(SAID.en);
  await shot(page, "replay-en", 1440);
});
