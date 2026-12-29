import { expect, test, type Page } from "@playwright/test";

/** Brief 374, mock mode (SAMPLE data): start the test from the connect page, tap at the machine on a phone, stop, read
 *  the result. SCREENSHOTS=1 also writes docs/pictures/374. */
const CONNECT = "/settings/integrations/connections";

const words = {
  en: { link: "Test on one machine", person: "Who is at the machine", start: "Start the test", stopped: "It stopped now",
    runs: "It runs again", first: "Save the reading: Counter on the machine at the start", last: "Save the reading: Counter on the machine at the end",
    firstBox: "Counter on the machine at the start", lastBox: "Counter on the machine at the end", skip: "Skip the cable test",
    stop: "Stop the test", confirm: "Yes, stop it now", result: "Result", sim: "Simulator, not a real machine", on: "On" },
  es: { link: "Probar en una máquina", person: "Quién está junto a la máquina", start: "Empezar la prueba", stopped: "Se ha parado ahora",
    runs: "Vuelve a funcionar", first: "Guardar la lectura: Contador de la máquina al inicio", last: "Guardar la lectura: Contador de la máquina al final",
    firstBox: "Contador de la máquina al inicio", lastBox: "Contador de la máquina al final", skip: "Omitir la prueba del cable",
    stop: "Detener la prueba", confirm: "Sí, detenerla ahora", result: "Resultado", sim: "Simulador, no es una máquina real", on: "" },
};


for (const locale of ["en", "es"] as const) {
  for (const width of [390, 768, 1440]) {
    test(`${locale} at ${width}: a run from the connect page to its result`, async ({ page }) => {
      test.setTimeout(90_000);
      const w = words[locale];
      await page.addInitScript((l) => window.localStorage.setItem("rl.locale", l), locale);
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
      const shot = async (name: string) => {
        expect(await fits(), name).toBe(true);
        if (process.env.SCREENSHOTS !== "1") return;
        await page.addStyleTag({ content: "nextjs-portal{display:none}" });     // the dev server's own badge
        await page.mouse.move(0, 0);
        await page.screenshot({ path: `../../docs/pictures/374/${name}-${locale}-${width}.jpg`, type: "jpeg", quality: 60, fullPage: width > 390 });
      };

      await page.goto(`${CONNECT}?id=conn-1`);
      await expect(page.getByRole("link", { name: w.link })).toBeVisible();
      await shot("connect");
      await page.getByRole("link", { name: w.link }).click();
      await page.getByLabel(w.person).fill("Sample Person");
      await shot("start");
      await page.getByRole("button", { name: w.start }).click();
      await expect(page.getByText(w.sim)).toBeVisible();
      await page.getByRole("textbox", { name: w.firstBox }).fill("1000");
      await page.getByRole("button", { name: w.first }).click();
      await page.getByRole("button", { name: w.stopped }).click();
      await shot("at-the-machine");
      await page.getByRole("button", { name: w.runs }).click();
      await page.getByRole("button", { name: w.skip }).click();
      await page.getByRole("textbox", { name: w.lastBox }).fill("1600");
      await page.getByRole("button", { name: w.last }).click();
      await page.getByRole("button", { name: w.stop }).click();
      await page.getByRole("button", { name: w.confirm }).click();
      await expect(page.getByRole("button", { name: w.stopped })).toHaveCount(0);
      await expect(page.getByRole("region", { name: w.result })).toContainText("600");
      await expect(page.locator('[data-line="outage"]')).toBeVisible();
      await shot("result");
    });
  }
}

test("a connection with no value yet cannot start a test", async ({ page }) => {
  await page.goto(`${CONNECT}/test?id=nothing-here`);
  await expect(page.getByRole("button", { name: words.en.start })).toHaveCount(0);
});

