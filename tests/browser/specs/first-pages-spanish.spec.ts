import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

/**
 * Brief 385, mock mode: somebody invited on a Spanish phone goes from the invite to their first floor page without
 * meeting an English word. Sign-in itself needs a real sign-in service: stack/z-first-pages.stack.ts.
 * SCREENSHOTS=1 also writes docs/screenshots/385.
 */
const PHONE = { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, locale: "es-MX" };
const EMAIL = "tom.sample@example.com";

/** What only the demo build draws around every page: its sample labels and tour. A real company has none of them. */
const DEMO_BUILD = new Set(["Sample plant", "Sample data", "Take the tour"]);

/** Words of English that are not also Spanish. */
const ENGLISH = /\b(the|and|your|you|to|with|for|of|is|are|sign|plant|work|open|add|back|next|name|join|role|today|invite|invited|search|more|home|scan|find|my|all|code|machine|orders|incidents|nothing|off|company|owner|copy|loading|from|send|email|what|happens|accept|start|skip|finish|continue|setup|report|file|data)\b/i;

/** Every visible word and spoken label, without the language switch (each language is named in itself) and without
 *  the sample company's own names, which are data. */
async function englishOn(page: Page, data: string[]): Promise<string[]> {
  const texts: string[] = await page.evaluate(() => {
    const seen = (el: Element) => {
      const s = getComputedStyle(el);
      return s.visibility !== "hidden" && el.getClientRects().length > 0 && !el.closest("[data-language-switch], [data-sample-data], .sr-only, nextjs-portal");
    };
    const out: string[] = [];
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      const el = n.parentElement;
      if (el && !el.closest("script, style") && seen(el) && n.textContent?.trim()) out.push(n.textContent.trim());
    }
    for (const el of document.querySelectorAll("[aria-label], [placeholder], [title]")) {
      if (!seen(el)) continue;
      for (const a of ["aria-label", "placeholder", "title"]) { const v = el.getAttribute(a); if (v) out.push(v); }
    }
    return out;
  });
  const strip = (s: string) => data.reduce((t, d) => t.split(d).join(" "), s);
  return [...new Set(texts)].filter((t) => !DEMO_BUILD.has(t) && ENGLISH.test(strip(t)));
}

const shots = async (page: Page, name: string) => {
  if (!process.env.SCREENSHOTS) return;
  const dir = path.resolve(__dirname, "../../../docs/screenshots/385");
  const was = page.viewportSize()!;
  await page.addStyleTag({ content: "nextjs-portal{display:none}" });
  for (const lang of ["en", "es"]) {
    const button = page.locator(`[data-language-switch] button[lang="${lang}"]`);
    if (await button.count()) await button.first().click();
    for (const width of [390, 768, 1440]) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      await page.mouse.move(0, 0);
      await page.screenshot({ path: path.join(dir, `${name}-${width}-${lang}.png`), fullPage: width !== 390 });
    }
  }
  await page.setViewportSize(was);
};

/** The demo keeps its invites in the browser: made on the team page, as its owner would. */
async function inviteLink(page: Page, job: string): Promise<string> {
  await page.goto("/settings/team");
  const form = page.locator("main form");
  await form.getByRole("textbox", { name: /^Email/ }).fill(EMAIL);
  await form.getByRole("combobox", { name: /^Job/ }).selectOption({ label: job });
  const box = form.getByRole("combobox", { name: /^Line/ });
  const option = box.locator("option", { hasText: "Filler line 1" });
  await expect(option).toHaveCount(1);
  await box.selectOption({ value: (await option.getAttribute("value"))! });
  await page.getByRole("button", { name: /^Send invite/ }).click();
  return page.getByLabel(`Invite link for ${EMAIL}`, { exact: true }).inputValue();
}

test.use(PHONE);

const FIRST_PAGE = [
  { job: "Technician", role: "Técnico", url: /\/my-work/, ready: (p: Page) => p.getByRole("heading", { level: 1, name: "Mi trabajo" }) },
  { job: "Operator", role: "Operador", url: /\/$/, ready: (p: Page) => p.getByTestId("operator-home").getByText("Paro actual") },
];

for (const first of FIRST_PAGE) {
  test(`from the invite to the first floor page (${first.job}) in Spanish on a phone, without an English word`, async ({ page }) => {
    const link = await inviteLink(page, first.job);
    await page.goto(link);
  
    const title = page.getByRole("heading", { level: 1 });
    await expect(title).toContainText("le invitó a");
    // Who, which plant and what happens next come before anything is asked for.
    const next = page.locator("[data-invite-next]");
    await expect(next).toBeVisible();
    expect((await next.boundingBox())!.y).toBeLessThan((await page.getByLabel("Su nombre").boundingBox())!.y);
    await expect(page.locator("[data-invite-role]")).toHaveText(first.role);
    await expect(page.locator("[data-invite-lines]")).toContainText("Filler line 1");
  
    const q = new URL(link).searchParams;
    const data = [q.get("by"), q.get("co"), q.get("pl"), "Filler line 1", "Racklore"].filter((x): x is string => !!x);
    expect(await englishOn(page, data)).toEqual([]);
    if (first.job === "Operator") {
      await shots(page, "invite");
      await page.locator('[data-language-switch] button[lang="es"]').click();
    }
  
    await page.getByRole("button", { name: "Aceptar y unirme" }).click();
    await expect(page).toHaveURL(first.url);
    await expect(first.ready(page)).toBeVisible();
    await expect(page.getByRole("status", { name: /Cargando/ })).toHaveCount(0);
    // The sample plant's own records are data, in the language they were written in.
    await page.evaluate(() => document.querySelectorAll("main ul, main select").forEach((e) => e.setAttribute("data-sample-data", "")));
    // Names of lines and machines are data too.
    const names = await page.locator("main h1, main p").allInnerTexts();
    const sample = names.flatMap((t) => t.match(/[A-Z][a-z]+ (line \d|press|cell)[^,.]*/g) ?? []);
    expect(await englishOn(page, [...data, ...sample])).toEqual([]);
  });
}

test("a used or cancelled invite says so and what to do", async ({ page }) => {
  const link = await inviteLink(page, "Technician");
  await page.getByRole("button", { name: `Revoke invite for ${EMAIL}` }).click();
  await expect(page.locator(`[data-team-row="${EMAIL}"]`)).toHaveCount(0);
  await page.goto(link);
  await page.getByRole("button", { name: "Aceptar y unirme" }).click();
  const dead = page.locator("[data-invite-dead]");
  await expect(dead).toContainText("Este enlace de invitación no funciona");
  await expect(dead).toContainText("que le envíe uno nuevo");
  await expect(dead.getByRole("link", { name: "Abrir Inicio" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Aceptar y unirme" })).toHaveCount(0);
  await shots(page, "invite-used");
});

test("the first setup speaks Spanish through its five steps, and switches to English on the spot", async ({ page }) => {
  await page.goto("/onboarding");
  const step = (n: number) => expect(page.getByText(`Paso ${n} de 5`)).toBeVisible();
  // The demo already has a company, so step 1 can be passed over.
  await step(1);
  await expect(page.getByRole("heading", { level: 1, name: "Prepare su espacio de trabajo" })).toBeVisible();
  await shots(page, "onboarding-1");
  await page.locator('[data-language-switch] button[lang="es"]').click();
  await page.getByRole("button", { name: /^Saltar, usar/ }).click();
  await step(2);
  await shots(page, "onboarding-2");
  await page.locator('[data-language-switch] button[lang="es"]').click();
  await page.getByRole("button", { name: /^(Ahora no|Continuar)$/ }).click();
  await step(3);
  await shots(page, "onboarding-3");
  await page.locator('[data-language-switch] button[lang="es"]').click();
  await page.getByRole("button", { name: "Saltar este paso" }).click();
  await step(4);
  await page.getByRole("radio", { name: /Proyecto de PLC/ }).click();
  await expect(page.getByText("2. Agregue el archivo")).toBeVisible();
  await shots(page, "onboarding-4");
  await page.locator('[data-language-switch] button[lang="es"]').click();
  await page.getByRole("button", { name: "Ver su primer informe" }).last().click();
  await step(5);
  await expect(page.getByRole("button", { name: "Terminar la configuración" })).toBeVisible();
  await shots(page, "onboarding-5");

  await page.locator('[data-language-switch] button[lang="en"]').click();
  await expect(page.getByRole("button", { name: "Finish setup" })).toBeVisible();
});

test("the sign-in sentence follows the browser and its switch", async ({ page }) => {
  await page.goto("/login");
  await expect(page.locator("[data-pitch]")).toContainText("Nunca escribe en un PLC, MES o CMMS.");
  expect(await englishOn(page, ["Racklore"])).toEqual([]);
  await page.locator('[data-language-switch] button[lang="en"]').click();
  await expect(page.locator("[data-pitch]")).toContainText("It never writes to a PLC, MES or CMMS.");
  await page.reload();
  await expect(page.locator("[data-pitch]")).toContainText("It never writes");
});
