import { expect, test } from "@playwright/test";

/** Brief 377, mock mode (SAMPLE data): the connection page says what the source says it is, and so does the test's
 *  result. SCREENSHOTS=1 also writes docs/pictures/377. */
const CONNECT = "/settings/integrations/connections";

const words = {
  en: { card: "What the source says it is", claim: "not a proof", change: "This looks like another device",
    link: "Test on one machine", person: "Who is at the machine", start: "Start the test", stop: "Stop the test",
    confirm: "Yes, stop it now", result: "Result" },
  es: { card: "Lo que la fuente dice que es", claim: "no una prueba", change: "Parece ser otro equipo",
    link: "Probar en una máquina", person: "Quién está junto a la máquina", start: "Empezar la prueba",
    stop: "Detener la prueba", confirm: "Sí, detenerla ahora", result: "Resultado" },
};

for (const locale of ["en", "es"] as const) {
  for (const width of [390, 768, 1440]) {
    test(`${locale} at ${width}: who the source is, on the connection and on the result`, async ({ page }) => {
      test.setTimeout(90_000);
      const w = words[locale];
      await page.addInitScript((l) => window.localStorage.setItem("rl.locale", l), locale);
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      const shot = async (name: string) => {
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), name).toBe(true);
        if (process.env.SCREENSHOTS !== "1") return;
        await page.addStyleTag({ content: "nextjs-portal{display:none}" });     // the dev server's own badge
        await page.mouse.move(0, 0);
        await page.screenshot({ path: `../../docs/pictures/377/${name}-${locale}-${width}.jpg`, type: "jpeg", quality: 60, fullPage: width > 390 });
      };

      await page.goto(`${CONNECT}?id=conn-1`);
      const card = page.getByLabel(w.card);
      await expect(card).toContainText("SAMPLE-0042");
      await expect(card).toContainText(w.claim);
      await expect(card).toContainText(w.change);
      await expect(card).toContainText("SAMPLE-0007");            // before
      if (width === 390) await card.scrollIntoViewIfNeeded();      // wider shots take the whole page
      await shot("connection");

      await page.getByRole("link", { name: w.link }).click();
      await page.getByLabel(w.person).fill("Sample Person");
      await page.getByRole("button", { name: w.start }).click();
      await page.getByRole("button", { name: w.stop }).click();
      await page.getByRole("button", { name: w.confirm }).click();
      await expect(page.getByRole("region", { name: w.result })).toBeVisible();
      const run = page.locator("section", { hasText: "Sample OPC UA Server" }).filter({ visible: true });  // the run's card
      await expect(run).toContainText(w.claim);
      if (width === 390) await run.evaluate((el) => el.scrollIntoView({ block: "start" }));
      await shot("result");
    });
  }
}
