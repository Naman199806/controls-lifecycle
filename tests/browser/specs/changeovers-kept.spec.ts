import { expect, test } from "@playwright/test";

/** Brief 380, mock mode (SAMPLE data): a changeover keeps the values it came from, and says when the raw readings around
 *  it were removed. SCREENSHOTS=1 also writes docs/pictures/380. The keeping itself is tested on a real database in
 *  tests/e2e/test_zz_changeovers_kept.py. */
const WORDS = {
  en: { title: "The values it came from", removed: "were removed", product: "Product tag:" },
  es: { title: "Valores de los que sale", removed: "se eliminaron", product: "Etiqueta de producto:" },
};

for (const locale of ["en", "es"] as const) {
  for (const width of [390, 768, 1440]) {
    test(`${locale} at ${width}: a changeover keeps its values after the raw readings are gone`, async ({ page }) => {
      await page.addInitScript((l) => {
        window.localStorage.setItem("rl.locale", l);
        window.localStorage.setItem("rl.sample.rawRemoved", "1");
      }, locale);
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.goto("/lines/line-a1/changeovers");
      const entry = page.getByTestId("changeover-entry").filter({ visible: true }).first();
      await entry.getByRole("button").first().click();
      const kept = entry.getByRole("region", { name: WORDS[locale].title });
      await expect(kept).toContainText(WORDS[locale].product);
      await expect(kept.locator("[data-raw-removed]")).toContainText(WORDS[locale].removed);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
      if (process.env.SCREENSHOTS !== "1") return;
      await page.addStyleTag({ content: "nextjs-portal{display:none}" });
      await kept.scrollIntoViewIfNeeded();
      await page.mouse.move(0, 0);
      await page.screenshot({ path: `../../docs/pictures/380/changeovers-${locale}-${width}.jpg`, type: "jpeg", quality: 60 });
    });
  }
}

test("nothing removed: the values are shown and nothing says they are gone", async ({ page }) => {
  await page.goto("/lines/line-a1/changeovers");
  const entry = page.getByTestId("changeover-entry").filter({ visible: true }).first();
  await entry.getByRole("button").first().click();
  await expect(entry.getByRole("region", { name: WORDS.en.title })).toContainText(WORDS.en.product);
  await expect(page.locator("[data-raw-removed]")).toHaveCount(0);
});
