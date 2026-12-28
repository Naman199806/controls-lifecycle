import { expect, test } from "@playwright/test";

/**
 * Brief 367: the fleet page and the plant's own page show the same plant PC line with three steps. Mock project (sample
 * data; the status page shows the sample only when localStorage asks). PICTURES=<folder> saves the pull request's.
 */
const SENTENCE = "Disk full in about 5 days at this rate (10.2 GB free).";
const PAGES = [["fleet", "/admin/collectors"], ["status", "/trust/status/t-a"]] as const;

for (const [name, path] of PAGES) {
  for (const width of [390, 768, 1440]) {
    test(`${name}: the plant PC line and its steps @ ${width}`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.addInitScript(() => window.localStorage.setItem("racklore.sample.plant-pc", "1"));
      await page.goto(path);
      const list = page.getByRole("list", { name: "Plant PC" });
      await expect(list).toContainText(SENTENCE);
      await expect(list).toContainText("Restarted 4 times this week, always near 2:00.");
      await expect(list.getByRole("list").first().getByRole("listitem")).toHaveCount(3);
      await expect(list).toContainText("Not reported");
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
      if (process.env.PICTURES) {
        await list.scrollIntoViewIfNeeded();
        await page.waitForLoadState("networkidle");
        await page.screenshot({ path: `${process.env.PICTURES}/${name}-${width}.jpg`, type: "jpeg", quality: 80, fullPage: width > 390 });
      }
    });
  }
}

test("Spanish says the same", async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem("racklore.sample.plant-pc", "1");
    window.localStorage.setItem("rl.locale", "es");
  });
  await page.goto("/trust/status/t-a");
  await expect(page.getByRole("list", { name: "PC de planta" })).toContainText("A este ritmo el disco se llena en unos 5 días (10.2 GB libres).");
});
