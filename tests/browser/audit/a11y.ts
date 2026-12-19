import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";

/**
 * Brief 272: the accessibility audit, shared by the a11y-* specs.
 *
 * - `runAxe` returns the serious and critical axe findings of the page as it stands.
 * - `THEMES` are the two looks every route is checked in. "sunlight" is the high-contrast palette of brief 251; it is
 *   scoped to the floor wrappers in the app, so the audit also puts the same switch on <html> to hold every other
 *   page to the 7:1 palette (a stricter test than the app asks for).
 * - `settle` waits for the page to stop moving, so the findings are about the page and not about a loading frame.
 */
export type Theme = "light" | "sunlight";
export const THEMES: Theme[] = ["light", "sunlight"];
export const WIDTHS = [390, 1440] as const;
export const DISPLAY_KEY = "racklore.floor.display.v1";

export interface Finding { rule: string; impact: string; url: string; theme: Theme; width: number; target: string; nodes: number; hint: string }

/** Key of a finding, stable across runs: rule + page + first element. Used by the gate to tell new from known. */
export const findingKey = (f: Pick<Finding, "rule" | "url" | "target">) => `${f.rule} | ${f.url} | ${f.target}`;

/** Put the page in a theme before any script runs, so the first paint is already the right one. */
export async function useTheme(page: Page, theme: Theme): Promise<void> {
  await page.addInitScript(([key, sunlight]) => {
    try { window.localStorage.setItem(key as string, JSON.stringify({ contrast: sunlight, size: "normal", glove: true, auto: false })); } catch { /* storage off */ }
    if (sunlight) document.documentElement.setAttribute("data-floor-contrast", "on");
  }, [DISPLAY_KEY, theme === "sunlight"] as const);
}

export async function settle(page: Page): Promise<void> {
  await page.locator("main").first().waitFor({ timeout: 8_000 }).catch(() => undefined);
  await page.waitForLoadState("networkidle", { timeout: 5_000 }).catch(() => undefined);
}

export async function runAxe(page: Page, theme: Theme, width: number): Promise<Finding[]> {
  const url = new URL(page.url()).pathname;
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  return violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => ({
      rule: v.id, impact: v.impact ?? "", url, theme, width,
      target: v.nodes[0]?.target.join(" ") ?? "", nodes: v.nodes.length,
      hint: v.nodes[0]?.failureSummary?.split("\n")[1]?.trim() ?? "",
    }));
}

export const describe = (f: Finding) => `${f.rule} (${f.impact}) on ${f.url} @${f.width} ${f.theme}: ${f.nodes} node(s), e.g. ${f.target} | ${f.hint}`;

/**
 * Names that axe does not demand: a table needs a caption (or a label), a chart needs a name and a text view
 * (the "Show as table" toggle of the 249 chart kit is also the screen-reader view), an icon-only control needs a name.
 * Runs in the page; returns one line per problem, each naming the element.
 */
export async function nameProblems(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = [];
    const shown = (el: Element) => {
      const r = (el as HTMLElement).getBoundingClientRect();
      const st = getComputedStyle(el);
      return r.width > 0 && r.height > 0 && st.visibility !== "hidden" && st.display !== "none" && !el.closest("[hidden], [aria-hidden='true'], [inert]");
    };
    const where = (el: Element) => {
      const id = (el as HTMLElement).id ? `#${(el as HTMLElement).id}` : "";
      const cls = typeof (el as HTMLElement).className === "string" ? (el as HTMLElement).className.split(/\s+/).filter(Boolean).slice(0, 3).join(".") : "";
      return `${el.tagName.toLowerCase()}${id}${cls ? "." + cls : ""}`;
    };
    const text = (el: Element | null) => (el?.textContent ?? "").replace(/\s+/g, " ").trim();
    const labelled = (el: Element) => {
      if (text(document.getElementById(el.getAttribute("aria-labelledby") ?? "__none__"))) return true;
      if ((el.getAttribute("aria-label") ?? "").trim()) return true;
      if ((el.getAttribute("title") ?? "").trim()) return true;
      return false;
    };

    for (const t of Array.from(document.querySelectorAll("table"))) {
      if (!shown(t) || ["presentation", "none"].includes(t.getAttribute("role") ?? "")) continue;
      if (!text(t.querySelector(":scope > caption")) && !labelled(t)) out.push(`table without a caption: ${where(t)} (${text(t.querySelector("th")).slice(0, 30)})`);
    }

    for (const f of Array.from(document.querySelectorAll("figure[data-chart]"))) {
      if (!shown(f) || f.querySelector("[data-chart-skeleton]")) continue;
      const empty = !f.querySelector("svg, [data-chart-table], [role=img]");
      if (empty) continue;                                                          // a NextStep stands in: it is text
      if (!text(f.querySelector("figcaption span"))) out.push(`chart without a title: ${where(f)}`);
      const showsTable = !!f.querySelector("[data-chart-table]");
      const toggle = Array.from(f.querySelectorAll("button")).some((b) => /table|chart/i.test(text(b)));
      if (!showsTable && !toggle) out.push(`chart without a text view (Show as table): ${where(f)} "${text(f.querySelector("figcaption")).slice(0, 40)}"`);
      for (const s of Array.from(f.querySelectorAll("svg[role=img], [role=img]"))) {
        if (shown(s) && !labelled(s)) out.push(`chart image without a name: ${where(s)} in "${text(f.querySelector("figcaption")).slice(0, 40)}"`);
      }
    }

    // Any other graphic that claims to be an image needs a name too (decorative ones are aria-hidden).
    for (const s of Array.from(document.querySelectorAll("svg[role=img], [role=img]"))) {
      if (s.closest("figure[data-chart]") || !shown(s)) continue;
      if (!labelled(s) && !text(s.querySelector("title"))) out.push(`image without a name: ${where(s)}`);
    }

    // Icon-only controls: no words, no label, no title, no image alt inside.
    for (const b of Array.from(document.querySelectorAll("button, a[href], [role=button], [role=link], [role=tab], [role=menuitem]"))) {
      if (!shown(b) || labelled(b)) continue;
      if (text(b).replace(/[•·+×x✕✓▾▸←→↑↓]/gi, "").trim()) continue;
      if (Array.from(b.querySelectorAll("img[alt]")).some((i) => (i.getAttribute("alt") ?? "").trim())) continue;
      if (text(b.querySelector("svg title, .sr-only"))) continue;
      out.push(`icon control without a name: ${where(b)}`);
    }
    return out;
  });
}
