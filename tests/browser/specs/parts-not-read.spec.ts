/** Parts made while not read (brief 383), mock mode: each page that shows parts for a shift or longer says how many of
 *  them were not read, at 390, 768 and 1440, in English and Spanish. SCREENSHOTS=1 saves docs/pictures/383/. */
import { expect, test, type Locator, type Page } from "@playwright/test";

const LINE = "/lines/line-a1";
const visible = { visible: true } as const;
const WIDTHS = [390, 768, 1440];

const PAGES: [string, (page: Page, width: number) => Promise<Locator>][] = [
  ["kpis", async (page) => { await page.goto(`${LINE}/kpis`); return page.locator("section[data-parts-not-read]").filter(visible).first(); }],
  ["shift-report", async (page) => { await page.goto(`${LINE}/shift?report=rep-demo`); return page.locator("section[data-parts-not-read]").filter(visible).first(); }],
  ["live-check", async (page) => { await page.goto(`${LINE}/kpi-check?view=live`); return page.locator("section[data-parts-not-read]").filter(visible).first(); }],
  ["machine-card", async (page, width) => {
    await page.goto("/plants");
    const trigger = page.getByRole("button", { name: /Filler PLC cell/ }).first();
    await trigger.scrollIntoViewIfNeeded();
    if (width < 500) await trigger.click();
    else await trigger.hover();
    return page.locator('[data-machine-card="mach-filler"] section[data-parts-not-read]');
  }],
];

for (const [name, open] of PAGES) {
  test(`parts not read on ${name}`, async ({ page }) => {
    test.setTimeout(90_000);
    for (const lang of ["en", "es"]) {
      await page.addInitScript((l) => window.localStorage.setItem("rl.locale", l), lang);
      for (const width of WIDTHS) {
        await page.setViewportSize({ width, height: 900 });
        const note = await open(page, width);
        await expect(note).toContainText("40");
        await expect(note).toContainText(lang === "en" ? "while not read" : "sin lectura");
        await expect(note).toContainText("OEE");
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
        if (process.env.SCREENSHOTS !== "1") continue;
        await note.scrollIntoViewIfNeeded();
        await page.mouse.move(width < 500 ? 0 : width - 1, 0);
        if (name === "machine-card") await open(page, width).then((n) => n.scrollIntoViewIfNeeded());
        await page.screenshot({ path: `../../docs/pictures/383/${name}-${lang}-${width}.png` });
      }
    }
  });
}
