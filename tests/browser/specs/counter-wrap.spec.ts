import { expect, test, type Locator, type Page } from "@playwright/test";

/**
 * Brief 382: the connect page says where each counter starts again and takes a person's setting; "does it add up" on
 * the KPI check page shows a wrap with its two readings and the parts it gave. Mock project, sample data.
 * SCREENSHOTS=1 saves the pictures of the pull request.
 */
const visible = { visible: true };

async function fits(page: Page, part: Locator, name: string) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  if (process.env.SCREENSHOTS !== "1") return;
  await page.mouse.move(0, 0);
  await part.screenshot({ path: `../../docs/pictures/382/${name}.png` });
}

const WORDS = {
  en: { title: "Counters", found: "Starts again after 32,767, seen 4 times.", change: "Change", how: "How it starts again",
    save: "Save", byHand: "it is reset by hand", adds: "Does it add up?", check: "Check", wrap: "started again after" },
  es: { title: "Contadores", found: "Vuelve a empezar después de 32.767, visto 4 veces.", change: "Cambiar", how: "Cómo vuelve a empezar",
    save: "Guardar", byHand: "se pone a cero a mano", adds: "¿Cuadra la cuenta?", check: "Comprobar", wrap: "volvió a empezar" },
};

for (const [lang, w] of Object.entries(WORDS)) {
  for (const width of [390, 768, 1440]) {
    test(`a counter's limit is shown and set, and the check shows a wrap @ ${lang} ${width}`, async ({ page }) => {
      await page.addInitScript((l) => window.localStorage.setItem("rl.locale", l), lang);
      await page.setViewportSize({ width, height: 900 });

      await page.goto("/settings/integrations/connections?id=conn-1");
      const panel = page.getByRole("region", { name: w.title }).filter(visible);
      await expect(panel).toContainText(w.found);
      await panel.scrollIntoViewIfNeeded();
      await fits(page, panel, `counters-${lang}-${width}`);
      await panel.getByRole("button", { name: w.change }).first().click();
      await panel.getByLabel(w.how).selectOption("hand");
      await fits(page, panel, `counters-change-${lang}-${width}`);
      await panel.getByRole("button", { name: w.save }).click();
      await expect(panel).toContainText(w.byHand);

      await page.goto("/lines/line-a1/kpi-check?view=live");
      const card = page.getByRole("region", { name: w.adds }).filter(visible);
      await card.getByRole("button", { name: w.check }).click();
      await expect(card.getByRole("list")).toContainText(w.wrap);
      await expect(card.getByRole("list")).toContainText("32750");
      await card.scrollIntoViewIfNeeded();
      await fits(page, card, `adds-up-wrap-${lang}-${width}`);
    });
  }
}
