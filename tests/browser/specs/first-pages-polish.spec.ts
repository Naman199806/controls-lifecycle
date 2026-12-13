import { expect, test, type Page } from "@playwright/test";

/** Brief 169: the four pages a plant manager sees first look finished on a laptop and a phone. */
const PAGES = [
  { name: "home", path: "/" },
  { name: "line-overview", path: "/lines/line-a1" },
  { name: "results", path: "/settings/plan" },
  { name: "pilot", path: "/admin/pilots/0190a1b2-0000-7000-8000-000000000003" },
];

async function settle(page: Page, path: string) {
  await page.goto(path);
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
  await page.waitForLoadState("networkidle");
}

/** Visible text under 12px and buttons under 44px tall (phone), measured in the page. */
async function audit(page: Page) {
  return page.evaluate(() => {
    const vis = (el: Element) => {
      const r = (el as HTMLElement).getBoundingClientRect();
      const s = getComputedStyle(el as HTMLElement);
      return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none";
    };
    const small = new Set<string>();
    for (const el of Array.from((document.querySelector("main") ?? document.body).querySelectorAll("*"))) {
      if (!vis(el)) continue;
      const own = Array.from(el.childNodes).some((n) => n.nodeType === 3 && (n.textContent ?? "").trim().length > 0);
      if (!own) continue;
      const px = parseFloat(getComputedStyle(el).fontSize);
      if (px < 12) small.add(`${el.tagName.toLowerCase()} ${px}px "${(el.textContent ?? "").trim().slice(0, 30)}"`);
    }
    const short = new Set<string>();
    for (const el of Array.from(document.querySelectorAll("main button, main a[class*='whitespace-nowrap'][class*='rounded-md'], main [role=button]"))) {
      // A glossary term inside a sentence (brief 174) is an inline target: WCAG 2.5.8 exempts it from the size rule.
      if (el.hasAttribute("data-explain")) continue;
      if (!vis(el)) continue;
      if (el.tagName === "A" && el.closest("nav")) continue; // settings section links are navigation (app/settings/layout, not owned here)
      if (el.closest("[aria-label=\"Line sections\"]")) continue; // the tab row is shell navigation (components/ui/section-nav), scrolls inside itself
      if ((el.textContent ?? "").trim() === "More") continue; // the tab row's More menu is components/ui/section-nav (not owned here)
      if (el.closest("[data-copy-link]") || /^Copy link/.test(el.getAttribute("aria-label") ?? "")) continue; // CopyButton lives in features/tenants (not owned here)
      const h = (el as HTMLElement).getBoundingClientRect().height;
      if (h < 44) short.add(`${el.tagName.toLowerCase()} ${Math.round(h)}px "${(el.textContent ?? "").trim().slice(0, 30)}"`);
    }
    return { small: [...small], short: [...short], overflow: document.documentElement.scrollWidth - window.innerWidth };
  });
}

for (const p of PAGES) {
  test.describe(p.name, () => {
    test("phone 390: no horizontal scroll, text at least 12px, buttons at least 44px", async ({ page }) => {
      await page.setViewportSize({ width: 390, height: 844 });
      await settle(page, p.path);
      if (process.env.SHOTS) await page.screenshot({ path: `../../docs/screenshots/169/${process.env.SHOTS}-${p.name}-390.png`, fullPage: true });
      const a = await audit(page);
      expect(a.overflow, "horizontal overflow in px").toBeLessThanOrEqual(0);
      expect(a.small, "text under 12px").toEqual([]);
      expect(a.short, "buttons under 44px").toEqual([]);
    });

    test("laptop 1440: text at least 12px", async ({ page }) => {
      await settle(page, p.path);
      if (process.env.SHOTS) await page.screenshot({ path: `../../docs/screenshots/169/${process.env.SHOTS}-${p.name}-1440.png`, fullPage: true });
      const a = await audit(page);
      expect(a.small, "text under 12px").toEqual([]);
    });
  });
}
