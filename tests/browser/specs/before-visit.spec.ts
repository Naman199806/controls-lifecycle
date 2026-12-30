import { expect, test } from "@playwright/test";

/** Brief 378: the shop opens "Before the visit" with no account, answers, and gets one of the answers; the visit list
 *  prints on one page; the connect page links to it. SCREENSHOTS=1 also writes docs/pictures/378. */
const words = {
  en: { show: "Show the answer", can: "We can read this", canIf: "We can, if ...", ask: "Ask us", result: "The answer",
    maker: "Who made the control (PLC)? It is printed on it.", model: "The model or order number, as printed on the PLC",
    server: "Does a program on a PC already show live values from this machine?", port: "Is there a free network port on the PLC, or on a switch in the same cabinet?",
    approver: "Who may say yes to connecting it? A name or a job title.", pc: "Is there a Windows PC beside the machine, or on the same network, that may stay on?",
    counter: "Does the machine show a parts counter on its screen?", open: "Before the visit: what the shop should check", list: "Visit list" },
  es: { show: "Ver la respuesta", can: "Podemos leerla", canIf: "Podemos, si ...", ask: "Consúltenos", result: "La respuesta",
    maker: "¿Quién fabricó el control (PLC)? Está impreso en él.", model: "El modelo o número de pedido, tal como está impreso en el PLC",
    server: "¿Ya hay un programa en una PC que muestre valores en vivo de esta máquina?", port: "¿Hay un puerto de red libre en el PLC, o en un switch del mismo gabinete?",
    approver: "¿Quién puede autorizar la conexión? Un nombre o un puesto.", pc: "¿Hay una PC con Windows junto a la máquina, o en la misma red, que pueda quedar encendida?",
    counter: "¿La máquina muestra un contador de piezas en su pantalla?", open: "Antes de la visita: qué debe revisar el taller", list: "Lista de la visita" },
};

for (const locale of ["en", "es"] as const) {
  for (const width of [390, 768, 1440]) {
    test(`${locale} at ${width}: the shop answers without an account and gets an answer`, async ({ page }) => {
      test.setTimeout(90_000);
      const w = words[locale];
      await page.addInitScript((l) => window.localStorage.setItem("rl.locale", l), locale);
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      const shot = async (name: string) => {
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), name).toBe(true);
        if (process.env.SCREENSHOTS !== "1") return;
        await page.addStyleTag({ content: "nextjs-portal{display:none}" });
        await page.mouse.move(0, 0);
        await page.screenshot({ path: `../../docs/pictures/378/${name}-${locale}-${width}.jpg`, type: "jpeg", quality: 60, fullPage: true });
      };

      await page.goto("/settings/integrations/connections");
      await expect(page.getByRole("link", { name: w.open })).toBeVisible();
      await shot("connect");

      await page.goto("/before-visit");
      await expect(page.locator("[data-shell-chrome]").first()).toBeHidden();
      await shot("questions");
      await page.getByRole("main").getByLabel(w.maker).selectOption("rockwell");
      await page.getByRole("textbox", { name: w.model }).fill("1769-L33ER");
      await page.getByRole("main").getByLabel(w.server).selectOption("none");
      await page.getByRole("main").getByLabel(w.port).selectOption("yes");
      await page.getByRole("textbox", { name: w.approver }).fill("Sample Owner");
      await page.getByRole("main").getByLabel(w.pc).selectOption("yes");
      await page.getByRole("main").getByLabel(w.counter).selectOption("yes");
      await page.getByRole("button", { name: w.show }).click();
      const answer = page.getByRole("region", { name: w.result });
      await expect(answer.getByRole("heading", { name: w.can, exact: true })).toBeVisible();

      await page.getByRole("main").getByLabel(w.maker).selectOption("siemens");
      await page.getByRole("textbox", { name: w.model }).fill("CPU 1214C");
      await expect(answer.getByRole("heading", { name: w.canIf })).toBeVisible();
      await expect(answer).toContainText("PUT/GET");
      await shot("answer");

      await page.getByRole("textbox", { name: w.model }).fill("Sample unknown model");
      await expect(answer.getByRole("heading", { name: w.ask })).toBeVisible();

      await page.goto("/before-visit/list");
      await expect(page.getByRole("heading", { name: w.list })).toBeVisible();
      await shot("list");
      await page.emulateMedia({ media: "print" });
      // one printed page: A4 at 96 dpi less the browser's own margins
      await page.setViewportSize({ width: 718, height: 1047 });
      expect(await page.evaluate(() => document.querySelector("[data-bare-page] main")!.getBoundingClientRect().height)).toBeLessThanOrEqual(1047);
    });
  }
}
