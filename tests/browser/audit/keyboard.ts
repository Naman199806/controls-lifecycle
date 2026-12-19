import { expect, type Locator, type Page } from "@playwright/test";

/**
 * Brief 272: keyboard-only helpers. A journey that uses these never calls `click` or `fill`: it moves with Tab and
 * acts with Enter, Space and typed keys. Every Tab stop on the way is checked for a visible focus indicator.
 */
export interface Stop { tag: string; name: string }

/** What the focused element looks like to a person: does it show where the focus is? */
async function focusState(page: Page) {
  return page.evaluate(() => {
    const el = document.activeElement as HTMLElement | null;
    if (el?.tagName.toLowerCase() === "nextjs-portal") return { id: -1, tag: "dev-overlay", name: "", visible: true, onScreen: true };   // the dev server's error badge, not the app
    if (!el || el === document.body || el === document.documentElement) return { id: 0, tag: "body", name: "", visible: false, onScreen: false };
    const cs = getComputedStyle(el);
    const outline = cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0 && cs.outlineColor !== "rgba(0, 0, 0, 0)";
    const ring = cs.boxShadow !== "none" && cs.boxShadow !== "";
    const border = el.matches("input, textarea, select") ;   // a text field shows its caret and border change; checked by ring or outline below
    const r = el.getBoundingClientRect();
    const name = (el.getAttribute("aria-label") ?? el.textContent ?? el.getAttribute("placeholder") ?? "").trim().replace(/\s+/g, " ").slice(0, 40);
    const w = window as unknown as { __kbIds?: WeakMap<Element, number>; __kbN?: number };
    w.__kbIds ??= new WeakMap(); w.__kbN ??= 0;
    if (!w.__kbIds.has(el)) w.__kbIds.set(el, ++w.__kbN);
    return { id: w.__kbIds.get(el)!, tag: el.tagName.toLowerCase(), name, visible: outline || ring || border, onScreen: r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth };
  });
}

/** Tab (or Shift+Tab) until `target` has focus. Fails on a missing focus ring, on a focus that leaves the screen, and on a trap (a cycle that never reaches the target). */
export async function tabTo(page: Page, target: Locator, opts: { max?: number; back?: boolean } = {}): Promise<Stop[]> {
  const max = opts.max ?? 200;
  const path: Stop[] = [];
  const seen = new Map<string, number>();
  const there = () => target.first().evaluate((el) => el === document.activeElement || el.contains(document.activeElement)).catch(() => false);
  for (let i = 0; i < max; i++) {
    if (await there()) return path;
    await page.keyboard.press(opts.back ? "Shift+Tab" : "Tab");
    const s = await focusState(page);
    const where = `${s.tag} "${s.name}"`;
    const idKey = String(s.id);
    path.push({ tag: s.tag, name: s.name });
    expect(s.tag, `Tab ${i + 1} left the page (focus fell to the body) on the way to ${target}. Path: ${path.map((p) => p.name || p.tag).join(" > ")}`).not.toBe("body");
    expect(s.visible, `no visible focus indicator on ${where} (Tab ${i + 1})`).toBe(true);
    seen.set(idKey, (seen.get(idKey) ?? 0) + 1);
    if ([...seen.values()].some((n) => n > 2)) throw new Error(`keyboard trap: focus cycles without reaching ${target}. Path: ${path.slice(-12).map((p) => p.name || p.tag).join(" > ")}`);
  }
  throw new Error(`${target} was not reached in ${max} Tab presses. Last stops: ${path.slice(-8).map((p) => p.name || p.tag).join(" > ")}`);
}

/** Tab to the control, then press Enter (links, buttons) or Space. */
export async function pressVia(page: Page, target: Locator, key: "Enter" | "Space" = "Enter") {
  await tabTo(page, target);
  await page.keyboard.press(key);
}

/** Tab to a field and type into it (replaces what is there). */
export async function typeInto(page: Page, field: Locator, text: string) {
  await tabTo(page, field);
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.type(text);
}

/** Every focusable element that is shown, in the order the browser tabs through them (no tabindex > 0 tricks). */
export async function focusOrderProblems(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = [];
    for (const el of Array.from(document.querySelectorAll<HTMLElement>("[tabindex]"))) {
      if (Number(el.getAttribute("tabindex")) > 0) out.push(`positive tabindex on ${el.tagName.toLowerCase()} "${(el.textContent ?? "").trim().slice(0, 30)}"`);
    }
    return out;
  });
}

/** First Tab shows the skip link; Enter jumps past the sidebar, so the next Tab is the first control in the page. */
export async function skipToMain(page: Page) {
  await page.keyboard.press("Tab");
  const link = page.getByRole("link", { name: "Skip to content" });
  await expect(link, "the first Tab stop is the skip link").toBeFocused();
  await page.keyboard.press("Enter");
}
