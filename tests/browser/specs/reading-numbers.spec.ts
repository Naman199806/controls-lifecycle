import { expect, test, type Page } from "@playwright/test";

/** Brief 394: an unclear column is said in words with a switch, and files read before can be compared. Sample data. */
const CSV = "WONUM,DESCRIPTION,ASSETNUM,WORKTYPE,REPORTDATE,DOWNTIME\nS-1,Sample jam,Sample press,CM,05/06/2026,\"1,250\"\n";
const STOPS = "Machine,Stop start,Minutes,Reason\nSample press,05/06/2026 08:00,\"1,250\",Sample jam\n";
const file = (name: string, text: string) => ({ name, mimeType: "text/csv", buffer: Buffer.from(text) });

async function shot(page: Page, name: string) {
  if (!process.env.SCREENSHOTS) return;
  for (const [w, h] of [[390, 844], [768, 1024], [1440, 900]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.getByTestId(name.startsWith("before") ? "past-import" : "reading-notes").first().scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${process.env.SCREENSHOTS}/${name}-${w}.png` });
  }
}

async function fits(page: Page) {
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
}

for (const locale of ["en", "es"] as const) {
  const es = locale === "es";
  test.describe(locale, () => {
    test.beforeEach(async ({ page }) => {
      await page.addInitScript((l) => window.localStorage.setItem("rl.locale", l), locale);
    });

    test("the work-order preview says how the dates were read, with a switch", async ({ page }) => {
      await page.goto("/work-orders/import", { waitUntil: "networkidle" });
      await page.locator('input[type="file"]').first().setInputFiles(file("sample-orders.csv", CSV));
      const notes = page.getByTestId("reading-notes");
      await expect(notes).toContainText(es ? "05/06/2026 se lee como 6 de mayo de 2026" : "05/06/2026 read as May 6, 2026");
      await shot(page, `orders-${locale}`);
      await fits(page);
      await notes.getByRole("button", { name: es ? "Leerlo como 5 de junio de 2026" : "Read it as June 5, 2026" }).click();
      await expect(notes).toContainText(es ? "se lee como 5 de junio de 2026" : "read as June 5, 2026");
    });

    test("the stop log reader says the number in words and switches it", async ({ page }) => {
      await page.goto("/try/mine", { waitUntil: "networkidle" });
      await page.locator('input[type="file"]').setInputFiles(file("sample-stops.csv", STOPS));
      const notes = page.getByTestId("reading-notes");
      await expect(notes).toContainText(es ? "mil doscientos cincuenta" : "one thousand two hundred fifty");
      await shot(page, `try-${locale}`);
      await fits(page);
      await notes.getByRole("button", { name: es ? "Leerlo como uno coma dos cinco" : "Read it as one point two five" }).click();
      await expect(notes).toContainText(es ? "se lee como uno coma dos cinco" : "read as one point two five");
    });

    test("files read before are listed where imports are listed, and compared without changing anything", async ({ page }) => {
      await page.goto("/add-data/source/work_orders", { waitUntil: "networkidle" });
      const row = page.getByTestId("past-import");
      await expect(row).toContainText("sample-work-orders.csv");
      await expect(page.getByText(es ? "Datos de ejemplo" : "Sample data").first()).toBeVisible();
      await row.locator('input[type="file"]').setInputFiles(file("sample-work-orders.csv", CSV));
      await expect(row.getByRole("status")).toContainText(es ? "Cambiarían 1 de 6" : "1 of 6 stored values would differ");
      await shot(page, `before-${locale}`);
      await fits(page);
    });
  });
}
