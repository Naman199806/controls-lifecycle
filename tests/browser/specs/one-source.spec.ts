import { expect, test, type Page } from "@playwright/test";

/** Brief 373, mock mode (SAMPLE data): under a number, which source it was counted from, where that changes, and a
 *  person's choice of the export. SCREENSHOTS=1 also writes docs/pictures/373. */
const PAGES = [
  { name: "line", path: "/lines/line-a1" },
  { name: "kpis", path: "/lines/line-a1/kpis" },
  { name: "review", path: "/lines/line-a1/review" },
  { name: "ask", path: "/lines/line-a1/ask" },
  { name: "roi", path: "/roi?line=line-a1" },
];

const note = (page: Page) => page.locator("[data-data-source]").filter({ visible: true }).first();

test("says the source and where it changes, and the export can be chosen and undone", async ({ page }) => {
  await page.goto("/lines/line-a1/kpis");
  const at = note(page);
  await expect(at).toContainText("live where it was read");
  await at.getByText("Where it changes").click();
  await expect(at.getByRole("listitem")).toHaveCount(2);
  await at.getByText("Use the export for a stretch").click();
  await at.getByLabel("From").fill("2026-11-02T06:00");
  await at.getByLabel("To").fill("2026-11-02T14:00");
  await at.getByLabel("Your name").fill("Sample Lead");
  await at.getByLabel("Why").fill("Counter was being replaced");
  await at.getByRole("button", { name: "Use the export" }).click();
  await expect(at).toContainText("Counter was being replaced (Sample Lead)");
  await at.getByRole("button", { name: "Undo" }).click();
  await expect(at).toContainText("Undone by Sample Lead");
});

for (const locale of ["en", "es"]) {
  for (const width of [390, 768, 1440]) {
    test(`${locale} at ${width}: the note fits the page`, async ({ page }) => {
      test.setTimeout(90_000);
      await page.addInitScript((l) => window.localStorage.setItem("rl.locale", l), locale);
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      for (const { name, path } of PAGES) {
        await page.goto(path);
        const at = note(page);
        await expect(at, name).toContainText(locale === "es" ? "Fuente:" : "Source:");
        const box = (await at.boundingBox())!;
        expect(box.x + box.width, name).toBeLessThanOrEqual(width);
        if (process.env.SCREENSHOTS !== "1") continue;
        await at.locator("summary").first().click();
        await at.evaluate((el) => el.scrollIntoView({ block: "center" }));
        await page.mouse.move(0, 0);
        await page.screenshot({ path: `../../docs/pictures/373/${name}-${locale}-${width}.jpg`, type: "jpeg", quality: 60 });
      }
    });
  }
}
