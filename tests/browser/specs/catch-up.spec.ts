import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 363: while a collector is still sending what it kept, the line, its KPI page and the handover say so in one
 * line. Mock project: the sample answer is put in localStorage (features/catch-up/api.ts). PICTURES=<folder> saves the
 * pictures of the pull request.
 */
const PAGES = [["line", "/lines/line-a1"], ["kpis", "/lines/line-a1/kpis"], ["handover", "/lines/line-a1/handover"]] as const;
const SATURDAY = () => {
  const d = new Date();
  d.setDate(d.getDate() - (((d.getDay() + 1) % 7) || 7));
  d.setHours(14, 0, 0, 0);
  return d.toISOString();
};

async function behind(page: Page, seconds: number | null) {
  await page.addInitScript(([body]) => window.localStorage.setItem("racklore.sample.catch-up", body!),
    [JSON.stringify({ catching_up: true, values_up_to: SATURDAY(), seconds_left: seconds })]);
}

const note = (page: Page) => page.getByRole("status").filter({ hasText: "Catching up" });

for (const [name, path] of PAGES) {
  for (const width of [390, 768, 1440]) {
    test(`${name} says how far it has caught up @ ${width}`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await behind(page, 7200);
      await page.goto(path);
      await expect(note(page)).toHaveText("Catching up: values up to Saturday 14:00 are in. About 2 hours left.");
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
      if (process.env.PICTURES) {
        await page.waitForLoadState("networkidle"); // the numbers under the line, loaded
        await page.screenshot({ path: `${process.env.PICTURES}/${name}-${width}.jpg`, type: "jpeg", quality: 80 });
      }
    });
  }
}

test("no measured rate shows no time", async ({ page }) => {
  await behind(page, null);
  await page.goto("/lines/line-a1");
  await expect(note(page)).toHaveText("Catching up: values up to Saturday 14:00 are in.");
});

test("nothing is said when nothing is catching up", async ({ page }) => {
  await page.goto("/lines/line-a1");
  await expect(page.getByRole("heading").first()).toBeVisible();
  await expect(note(page)).toHaveCount(0);
});
