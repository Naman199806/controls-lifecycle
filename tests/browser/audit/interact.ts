import { expect, type Locator, type Page } from "@playwright/test";
import { type Finding as CrawlFinding, listen } from "./crawl";

/**
 * Brief 112 interaction audit: on one page, click every enabled button and menu item that does not
 * delete or send, open and close every dialog, change every select, and submit every form empty and
 * filled. Records errors, dead buttons (nothing happens), dialogs that cannot close and lost focus.
 */
export interface Finding {
  url: string;
  kind: CrawlFinding["kind"] | "dead-button" | "dialog-stuck" | "focus-lost" | "dead-form";
  detail: string;
}

/** Controls the audit never clicks: anything that deletes, sends, signs out or leaves for good. */
export const DESTRUCTIVE =
  /\b(delete|remove|send|sign ?out|log ?out|reject|archive|discard|revoke|disconnect|reset|clear all|place order|order now|pay|purchase|approve|invite|share|publish|email|submit request|unlink|cancel subscription)\b/i;

/** Buttons whose job is a download or print: they do not change the page, which is fine. */
const QUIET = /\b(download|export|print|copy|csv|pdf)\b/i;

export const MAX_CONTROLS = 30;

/** Counts DOM mutations, URL changes, opened windows and downloads between arm() and read(). */
async function arm(page: Page) {
  await page.evaluate(() => {
    const w = window as unknown as { __audit?: { n: number; obs: MutationObserver } };
    w.__audit?.obs.disconnect();
    const state = { n: 0, obs: new MutationObserver((m) => { state.n += m.length; }) };
    state.obs.observe(document.body, { subtree: true, childList: true, attributes: true, characterData: true });
    w.__audit = state;
  });
}
async function mutations(page: Page): Promise<number> {
  // No counter means arm() ran in a document that has since been replaced: the click reloaded the page (e.g. the tour
  // switching the demo persona), which is a response, not a dead button.
  return page.evaluate(() => (window as unknown as { __audit?: { n: number } }).__audit?.n ?? 1).catch(() => 1);
}

/** Done as soon as the page moved or changed after a click; a control that does nothing costs the whole budget. */
async function answered(page: Page, url: string, budget = 350): Promise<void> {
  await expect.poll(async () => page.url() !== url || (await mutations(page)) > 0, { timeout: budget, intervals: [25, 50, 100] }).toBe(true).catch(() => {});
}

const openDialogs = (page: Page) => page.locator('[role="dialog"]:visible, [role="alertdialog"]:visible, dialog[open]');
const openMenus = (page: Page) => page.locator('[role="menu"]:visible, [role="listbox"]:visible');

/** Closes whatever is open (Escape, then a Close/Cancel button). Returns false when a dialog stays open. */
export async function closeOverlays(page: Page): Promise<boolean> {
  if ((await openDialogs(page).count()) === 0 && (await openMenus(page).count()) === 0) return true;
  await page.keyboard.press("Escape");
  await expect.poll(() => openDialogs(page).count(), { timeout: 500 }).toBe(0).catch(() => {});
  await page.locator('[role="menu"]:visible').first().waitFor({ state: "hidden", timeout: 1_000 }).catch(() => {});
  if ((await openDialogs(page).count()) === 0) return true;
  const dlg = openDialogs(page).last();
  const close = dlg.getByRole("button", { name: /^(close|cancel|done|back|×|✕)/i }).first();
  if (await close.count()) {
    await close.click({ timeout: 2_000 }).catch(() => {});
    await expect.poll(() => openDialogs(page).count(), { timeout: 500 }).toBe(0).catch(() => {});
  }
  return (await openDialogs(page).count()) === 0;
}

interface Control { role: "button" | "menuitem" | "tab"; name: string; nth: number }

/** Distinct, enabled, visible, non-destructive buttons in <main>, by accessible name. */
export async function controls(page: Page): Promise<Control[]> {
  const main = page.locator("main");
  const out: Control[] = [];
  const seen = new Map<string, number>();
  for (const role of ["button", "tab"] as const) {
    const all = main.getByRole(role);
    const n = await all.count();
    for (let i = 0; i < n && out.length < MAX_CONTROLS; i++) {
      const el = all.nth(i);
      if (!(await el.isVisible().catch(() => false)) || !(await el.isEnabled().catch(() => false))) continue;
      const name = ((await el.getAttribute("aria-label")) ?? (await el.innerText().catch(() => "")) ?? "").trim().replace(/\s+/g, " ");
      if (!name || DESTRUCTIVE.test(name)) continue;
      const type = await el.getAttribute("type");
      if (type === "submit") continue; // forms are exercised separately
      // The filter or tab already chosen: clicking it again rightly does nothing.
      const on = await el.evaluate((e) => ["aria-pressed", "aria-selected", "aria-checked"].some((a) => e.getAttribute(a) === "true")
        || (e.getAttribute("aria-current") ?? "false") !== "false", undefined, { timeout: 1_000 }).catch(() => true);
      if (on) continue;
      const key = `${role}|${name}`;
      const nth = seen.get(key) ?? 0;
      seen.set(key, nth + 1);
      if (nth > 0) continue; // one of each: repeated row buttons behave alike
      out.push({ role, name, nth });
    }
  }
  return out;
}

function locate(page: Page, c: Control): Locator {
  return page.locator("main").getByRole(c.role, { name: c.name, exact: true }).nth(c.nth);
}

/** Clicks one control and judges what happened. */
async function clickOne(page: Page, url: string, c: Control, findings: Finding[]) {
  const el = locate(page, c);
  if (!(await el.isVisible().catch(() => false))) return;
  const before = page.url();
  await arm(page);
  const popup = page.context().waitForEvent("page", { timeout: 600 }).catch(() => null);
  const download = page.waitForEvent("download", { timeout: 600 }).catch(() => null);
  const chooser = page.waitForEvent("filechooser", { timeout: 600 }).catch(() => null);
  try {
    await el.click({ timeout: 2_000 });
  } catch {
    return; // covered or detached after an earlier click: not this control's fault
  }
  await answered(page, before);
  const [pop, dl, fc] = await Promise.all([popup, download, chooser]);
  await pop?.close().catch(() => {});
  const changed = page.url() !== before || (await mutations(page)) > 0 || !!pop || !!dl || !!fc;
  if (!changed && !QUIET.test(c.name)) {
    findings.push({ url, kind: "dead-button", detail: `${c.role} "${c.name}" did nothing` });
  }
  // A section's "More" menu holds only links to sibling tabs (components/ui/section-nav.tsx): the link crawl already
  // opens every one of them, and clicking them here raced the tab bar's re-render on slow runners. Skip its items.
  if (/^More · /.test(c.name)) { await closeOverlays(page); return; }
  // A menu opened: click each of its items (re-opening the menu each time).
  const items = page.locator('[role="menu"]:visible:not([data-closed]):not([data-ending-style]) [role="menuitem"], [role="menu"]:visible:not([data-closed]):not([data-ending-style]) [role="menuitemradio"]');
  if ((await items.count()) > 0) {
    const names = (await items.allInnerTexts()).map((t) => t.trim().replace(/\s+/g, " ")).filter((t) => t && !DESTRUCTIVE.test(t)).slice(0, 8);
    await closeOverlays(page);
    for (const name of names) {
      if (!(await locate(page, c).isVisible().catch(() => false))) await page.goto(url, { waitUntil: "load" });
      await locate(page, c).click({ timeout: 2_000 }).catch(() => {});
      const item = page.locator('[role="menu"]:visible:not([data-closed]):not([data-ending-style])').getByRole("menuitem", { name, exact: true }).first();
      // Base UI menus open and close with a short transition: wait for the item to be there before judging it.
      if (!(await item.waitFor({ state: "visible", timeout: 1_500 }).then(() => true).catch(() => false))) continue;
      // A menu item that is a real link is not dead: the link crawl checks that its page loads, and a link to the page
      // already open rightly does nothing (like an item marked current). Judging links by how fast a slow runner
      // navigates made this check flaky and slow.
      // A live page re-renders its tab bar every few seconds, which can swap the menu item under us: look a few times.
      let href: string | null = null;
      for (let i = 0; i < 4 && !href; i++) {
        href = await page.locator('[role="menu"]:visible:not([data-closed]):not([data-ending-style])').getByRole("menuitem", { name, exact: true }).first()
          .getAttribute("href", { timeout: 500 }).catch(() => null);
      }
      // Ask the page in one step too: a live page can swap the item between our lookups, but its link stays a link.
      if (!href) {
        href = await page.evaluate((n) => {
          const a = [...document.querySelectorAll('[role="menu"] a[role="menuitem"][href]')].find((el) => (el.textContent ?? "").replace(/\s+/g, " ").trim().startsWith(n));
          return a ? a.getAttribute("href") : null;
        }, name).catch(() => null);
      }
      if (href) { await closeOverlays(page); continue; }
      const at = page.url();
      await arm(page);
      await item.click({ timeout: 2_000 }).catch(() => {});
      // A menu link navigates client-side; a slow CI runner can take longer than a fixed pause, so wait for the URL.
      // Done as soon as the page moved or changed; a slow runner gets up to 3 s.
      await answered(page, at, 3_000);
      if (page.url() === at && (await mutations(page)) === 0 && !QUIET.test(name)) {
        findings.push({ url, kind: "dead-button", detail: `menu item "${c.name} › ${name}" did nothing` });
      }
      await closeOverlays(page);
      if (page.url() !== at) await page.goto(url, { waitUntil: "load" });
    }
    return;
  }
  if ((await openDialogs(page).count()) > 0) {
    if (!(await closeOverlays(page))) {
      findings.push({ url, kind: "dialog-stuck", detail: `dialog opened by "${c.name}" did not close on Escape or Close/Cancel` });
      await page.goto(url, { waitUntil: "networkidle" });
      return;
    }
    // Focus goes back to the opener (or at least stays somewhere on the page).
    const focusOnBody = await page.evaluate(() => document.activeElement === document.body || document.activeElement === null);
    if (focusOnBody) findings.push({ url, kind: "focus-lost", detail: `focus went to <body> after closing the dialog from "${c.name}"` });
  } else {
    await closeOverlays(page);
  }
  if (new URL(page.url()).pathname !== new URL(before).pathname) await page.goto(url, { waitUntil: "networkidle" });
}

/** A plausible value for an input, by type. */
function sample(type: string, name: string): string | undefined {
  if (/email/i.test(type) || /email/i.test(name)) return "audit@example.com";
  if (type === "number") return "1";
  if (type === "date") return "2026-12-08";
  if (type === "datetime-local") return "2026-12-08T08:00";
  if (type === "time") return "08:00";
  if (type === "url") return "https://example.com";
  if (type === "tel") return "5550100";
  if (type === "password") return "Audit-password-1";
  if (["text", "search", "", "textarea"].includes(type)) return "Audit check";
  return undefined; // file, color, hidden, checkbox, radio: left alone
}

/** Submits each non-destructive form in <main>, empty and then filled. */
async function forms(page: Page, url: string, findings: Finding[]) {
  const count = await page.locator("main form").count();
  for (let i = 0; i < Math.min(count, 4); i++) {
    for (const mode of ["empty", "filled"] as const) {
      // A fresh page per submit, so a message left by the previous submit does not hide this one's.
      await page.goto(url, { waitUntil: "networkidle" });
      const form = page.locator("main form").nth(i);
      if (!(await form.isVisible().catch(() => false))) continue;
      const submit = form.locator('button[type="submit"], input[type="submit"], button:not([type])').last();
      if (!(await submit.count()) || !(await submit.isEnabled().catch(() => false))) continue;
      const label = ((await submit.innerText().catch(() => "")) || (await submit.getAttribute("value")) || "").trim();
      if (DESTRUCTIVE.test(label)) continue;
      const fields = form.locator("input:visible, textarea:visible, select:visible");
      const n = Math.min(await fields.count(), 20);
      for (let j = 0; j < n; j++) {
        const f = fields.nth(j);
        if (!(await f.isEditable({ timeout: 500 }).catch(() => false))) continue;
        const tag = await f.evaluate((e) => e.tagName.toLowerCase(), undefined, { timeout: 1_000 }).catch(() => "");
        if (!tag) continue;
        if (tag === "select") {
          if (mode === "filled") {
            const values = await f.locator("option").evaluateAll((os) => os.map((o) => (o as HTMLOptionElement).value).filter(Boolean));
            if (values.length) await f.selectOption(values[0], { timeout: 2_000 }).catch(() => {});
          }
          continue;
        }
        const type = tag === "textarea" ? "textarea" : ((await f.getAttribute("type")) ?? "text");
        const v = sample(type, (await f.getAttribute("name")) ?? (await f.getAttribute("id")) ?? "");
        if (v === undefined) continue;
        await f.fill(mode === "filled" ? v : "", { timeout: 1_000 }).catch(() => {});
      }
      // Blocked on purpose: native validation, or the form disabled its submit for this input.
      const blocked = (await form.evaluate((f) => !(f as HTMLFormElement).checkValidity(), undefined, { timeout: 1_000 }).catch(() => false))
        || !(await submit.isEnabled().catch(() => false));
      // An empty search has nothing to look for: doing nothing is the right answer.
      const emptySearch = mode === "empty" && (await form.getAttribute("role")) === "search";
      const before = page.url();
      await arm(page);
      await submit.click({ timeout: 2_000 }).catch(() => {});
      await answered(page, before, 400);
      const changed = page.url() !== before || (await mutations(page)) > 0;
      // Empty submit may be stopped by native validation (fine); otherwise something must answer.
      if (!changed && !blocked && !emptySearch) findings.push({ url, kind: "dead-form", detail: `form "${label}" (${mode}) gave no response` });
      await closeOverlays(page);
    }
  }
}

/** Changes every select (filters included) in <main> to its other options. */
async function selects(page: Page, url: string, findings: Finding[]) {
  // Start from a fresh page: an earlier click (a sample upload, say) may still be changing this one.
  await page.goto(url, { waitUntil: "networkidle" });
  const all = page.locator("main select:visible");
  const n = Math.min(await all.count(), 8);
  for (let i = 0; i < n; i++) {
    const s = page.locator("main select:visible").nth(i);
    if (!(await s.isEnabled({ timeout: 1_000 }).catch(() => false))) continue;
    if (await s.evaluate((e) => !!e.closest("form"), undefined, { timeout: 1_000 }).catch(() => true)) continue; // in a form: forms() covers it
    const values = await s.locator("option:not([disabled])").evaluateAll((os) => os.map((o) => (o as HTMLOptionElement).value)).catch(() => [] as string[]);
    for (const v of values.slice(0, 4)) {
      await s.selectOption(v, { timeout: 1_000 }).catch(() => {});
      await answered(page, page.url(), 150);
    }
    if (new URL(page.url()).pathname !== new URL(url, page.url()).pathname) await page.goto(url, { waitUntil: "networkidle" });
  }
  void findings;
}

export async function auditPage(page: Page, url: string): Promise<Finding[]> {
  const findings: Finding[] = [];
  let current = url;
  listen(page, () => current, findings as CrawlFinding[]);
  await page.goto(url, { waitUntil: "networkidle" });
  for (const c of await controls(page)) {
    current = `${url} › ${c.name}`;
    await clickOne(page, url, c, findings);
  }
  current = `${url} › selects`;
  await selects(page, url, findings);
  current = `${url} › forms`;
  await forms(page, url, findings);
  return findings;
}
