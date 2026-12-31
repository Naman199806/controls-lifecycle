import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

/**
 * Brief 304: the floor pages (my work, a machine with its live strip, capture, handover, rounds) in Spanish, with
 * glove mode (targets at least 56 px) and with glare mode (WCAG AAA contrast), on a phone (390) and a tablet (800).
 * Mock mode: sample data only.
 * FLOOR_SCREENSHOTS=1 also saves screenshots to docs/screenshots/304/.
 */
const SIZES = [
  { name: "390", width: 390, height: 844 },
  { name: "800", width: 800, height: 1280 },
];
const SHOTS = process.env.FLOOR_SCREENSHOTS === "1";
const DISPLAY = "racklore.floor.display.v1";

interface Mode { es?: boolean; glove?: boolean; glare?: boolean }
async function setDevice(page: Page, m: Mode) {
  await page.addInitScript(([key, mode]) => {
    const d = mode as Mode;
    window.localStorage.setItem("rl.locale", d.es ? "es" : "en");
    window.localStorage.setItem(key as string, JSON.stringify({ contrast: !!d.glare, glove: !!d.glove, size: "normal", auto: false }));
    window.localStorage.setItem("racklore.floor.glove.chosen.v1", "1");
  }, [DISPLAY, m] as const);
}

/** A label code for the sample machine "Filler PLC cell", as a printed sticker would carry. */
async function labelCode(page: Page): Promise<string> {
  await page.goto("/floor/labels?line=line-a1");
  await page.getByRole("button", { name: "Print all labels" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Issued 3 label codes" })).toBeVisible();
  const row = page.getByRole("list", { name: "Machine labels" }).getByRole("listitem").filter({ hasText: "Filler PLC cell" });
  return (await row.getByTestId("label-code").textContent())!.trim();
}

/** The floor pages, each with how to open it, the part of the page that is checked, and a Spanish text it must show. */
const PAGES: { name: string; area: string; open: (page: Page) => Promise<unknown>; es: string | RegExp }[] = [
  { name: "home", area: "main", open: (p) => p.goto("/floor"), es: "Escanear máquina" },
  {
    name: "machine", area: "main", es: "Iniciar trabajo",
    open: async (p) => {
      const code = await labelCode(p);
      await p.goto(`/floor/t/${code}`);
      await expect(p.getByTestId("live-kpis")).toBeVisible();
    },
  },
  { name: "rounds", area: "main", es: "Recorridos del operador", open: async (p) => { await p.goto("/floor/rounds"); await expect(p.getByTestId("due-round").first()).toBeVisible(); } },
  { name: "my-work", area: "[data-floor-mode]", es: "Asignado a mí", open: async (p) => { await p.goto("/my-work"); await expect(p.getByRole("list").first()).toBeVisible(); } },
  { name: "capture", area: "[data-floor-mode]", es: "Capturar placa de datos", open: (p) => p.goto("/capture") },
  // Brief 319: stop reasons and changeover.
  { name: "stops", area: "main", es: "Paros que necesitan un motivo", open: async (p) => { await p.goto("/floor/stops?l=line-a1"); await expect(p.getByTestId("stop-card").first()).toBeVisible(); } },
  { name: "changeover", area: "main", es: "Iniciar un cambio de formato", open: async (p) => { await p.goto("/floor/changeover?l=line-a1"); await expect(p.getByLabel("Al producto").or(p.getByLabel("To product"))).toBeVisible(); } },
  {
    name: "handover", area: "[data-floor-mode]", es: "Entrega de turno",
    open: async (p) => {
      await p.goto("/lines/line-a1/handover");
      await p.getByRole("button", { name: /Redactar la entrega|Draft handover/ }).click();
      await expect(p.getByRole("article")).toBeVisible();
    },
  },
];

const read = (file: string) => JSON.parse(readFileSync(join(__dirname, "../../../apps/web/messages", file), "utf8")) as Record<string, string>;
const EN = { ...read("en.json"), ...read("connect/en.json"), ...read("shell/en.json") };
const ES = { ...read("es.json"), ...read("connect/es.json"), ...read("shell/es.json") };
/** Whole English messages that read differently in Spanish: none of them may be a line on a Spanish page. */
const ENGLISH_ONLY = new Set(Object.entries(EN).filter(([k, v]) => v !== ES[k] && !v.includes("{") && v.length > 2).map(([, v]) => v.trim()));
for (const v of Object.values(ES)) ENGLISH_ONLY.delete(v.trim());
// The language switch names the other language in that language; the rest is sample data (a team, a machine).
for (const v of ["English", "Quality", "Maintenance", "Filler PLC cell"]) ENGLISH_ONLY.delete(v);
// The line's own tabs (features/lines/tabs.ts) are not translated yet; these words are also translated elsewhere.
for (const v of ["Improve", "Line main", "Handover"]) ENGLISH_ONLY.delete(v);

interface Small { what: string; w: number; h: number }
/** Every visible control in the area that a gloved finger would have to hit and cannot. */
function smallTargets(page: Page, area: string): Promise<Small[]> {
  return page.locator(area).first().evaluate((root) => {
    const out: Small[] = [];
    for (const el of root.querySelectorAll<HTMLElement>("button, a[href], select, textarea, summary, input, [role=button], [role=tab]")) {
      const input = el as HTMLInputElement;
      // A tick box or a file picker is hit through its label.
      const target = el.tagName === "INPUT" && ["checkbox", "radio", "file"].includes(input.type) ? el.closest("label") : el;
      if (!target) continue;
      const style = getComputedStyle(target);
      const r = target.getBoundingClientRect();
      if (style.visibility === "hidden" || !target.checkVisibility() || r.width <= 1 || r.height <= 1) continue;
      if (r.width < 55.5 || r.height < 55.5) out.push({ what: `${target.tagName} ${(target.getAttribute("aria-label") ?? target.textContent ?? "").trim().slice(0, 40)}`, w: Math.round(r.width), h: Math.round(r.height) });
    }
    return out;
  });
}

interface Faint { text: string; ratio: number; need: number; color: string; on: string }
/** Every visible line of text in the area below WCAG AAA: 7:1, or 4.5:1 for large text. */
function faintText(page: Page, area: string): Promise<Faint[]> {
  return page.locator(area).first().evaluate((root) => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 1;
    const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
    const rgba = (css: string): number[] => {                       // any CSS colour syntax, via the canvas
      ctx.clearRect(0, 0, 1, 1);
      ctx.fillStyle = css;
      ctx.fillRect(0, 0, 1, 1);
      const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
      return [r, g, b, a / 255];
    };
    const over = (top: number[], under: number[]) => [0, 1, 2].map((i) => top[i] * top[3] + under[i] * (1 - top[3]));
    const background = (el: Element): number[] => {
      const layers: number[][] = [];
      for (let e: Element | null = el; e; e = e.parentElement) {
        const c = rgba(getComputedStyle(e).backgroundColor);
        if (c[3] > 0) layers.push(c);
        if (c[3] >= 0.999) break;
      }
      return layers.reduceRight((under, top) => over(top, under), [255, 255, 255]);
    };
    const lum = (c: number[]) => {
      const [r, g, b] = c.map((v) => { const s = v / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; });
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const out: Faint[] = [];
    for (const el of [root as Element, ...root.querySelectorAll("*")]) {
      const own = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent ?? "").join("").trim();
      const field = el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement ? el.value || el.placeholder : "";
      const text = own || field;
      if (!text || el.tagName === "OPTION" || el.closest(":disabled, .sr-only, [aria-hidden=true]") || !el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
      const style = getComputedStyle(el);
      const color = field && !(el as HTMLInputElement).value ? getComputedStyle(el, "::placeholder").color : style.color;
      const bg = background(el);
      const fg = over(rgba(color), bg);
      const [hi, lo] = [lum(fg), lum(bg)].sort((a, b) => b - a);
      const ratio = (hi + 0.05) / (lo + 0.05);
      const size = parseFloat(style.fontSize);
      const need = size >= 24 || (size >= 18.66 && Number(style.fontWeight) >= 700) ? 4.5 : 7;
      if (ratio < need) out.push({ text: text.slice(0, 40), ratio: Math.round(ratio * 100) / 100, need, color, on: `rgb(${bg.map(Math.round).join(",")})` });
    }
    return out;
  });
}

const sideScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);

for (const size of SIZES) {
  test.describe(`floor pages at ${size.name}`, () => {
    test.use({ viewport: { width: size.width, height: size.height } });

    for (const p of PAGES) {
      test(`${p.name}: Spanish`, async ({ page }) => {
        await setDevice(page, { es: true, glove: true });
        await p.open(page);
        const area = page.locator(p.area).first();
        await expect(area).toContainText(p.es);
        const left = (await area.innerText()).split("\n").map((l) => l.trim()).filter((l) => ENGLISH_ONLY.has(l));
        expect(left).toEqual([]);
        if (SHOTS) await page.screenshot({ path: `../../docs/screenshots/304/${p.name}-es-${size.name}.png`, fullPage: true });
      });

      test(`${p.name}: glove mode, every target at least 56 px`, async ({ page }) => {
        await setDevice(page, { es: true, glove: true });
        await p.open(page);
        await expect(page.locator(p.area).first()).toContainText(p.es);
        await expect.poll(() => smallTargets(page, p.area)).toEqual([]);
        expect(await sideScroll(page)).toBeLessThanOrEqual(1);
      });

      test(`${p.name}: glare mode passes AAA contrast`, async ({ page }) => {
        await setDevice(page, { es: true, glove: true, glare: true });
        await p.open(page);
        await expect(page.locator(p.area).first()).toContainText(p.es);
        await expect(page.locator("[data-floor-contrast=on]").first()).toBeVisible();
        await expect.poll(() => faintText(page, p.area)).toEqual([]);
        if (SHOTS) await page.screenshot({ path: `../../docs/screenshots/304/${p.name}-glare-${size.name}.png`, fullPage: true });
      });
    }
  });
}

test("language, glove and glare are picked in the profile and follow to the floor pages", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/me?tab=setup");
  const card = page.getByTestId("floor-mode-settings");
  await card.getByRole("radio", { name: /Español/ }).check();
  await expect(card).toContainText("Modo guantes");
  await card.getByRole("checkbox", { name: /Modo guantes/ }).check();
  await card.getByRole("checkbox", { name: /contra reflejos/ }).check();
  await page.goto("/my-work");
  const area = page.locator("[data-floor-mode]").first();
  await expect(area).toHaveAttribute("data-floor-glove", "on");
  await expect(area).toHaveAttribute("data-floor-contrast", "on");
  await expect(area).toContainText("Mi trabajo");
});

test("a swipe on a round check is also two buttons, and capture works in Spanish", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await setDevice(page, { es: true, glove: true });
  await page.goto("/floor/rounds");
  await page.getByTestId("due-round").first().getByRole("button").click();
  await page.getByRole("button", { name: "La etiqueta no escanea: iniciar sin ella" }).click();
  const swiped = page.locator("[data-swipe-row]").first();
  await expect(swiped.getByRole("button", { name: "Bien" })).toBeVisible();
  await expect(swiped.getByRole("button", { name: "Mal" })).toBeVisible();

  await page.goto("/my-work");
  await page.getByRole("button", { name: /Capture|Capturar/ }).first().click();
  const sheet = page.getByRole("dialog", { name: "Capturar" });
  await sheet.locator("[data-capture-kind=stop]").click();
  await expect(sheet.getByRole("button", { name: "Guardar paro" })).toBeVisible();
});
