import { expect, type Locator, type Page, type TestInfo } from "@playwright/test";
import { paint } from "../specs/settle";
import { mkdirSync } from "node:fs";
import { join } from "node:path";

/**
 * Brief 144: a persona journey is a short story (docs/journeys.md) walked through the screens of the offline mock
 * build. A `Journey` runs its steps in order and checks, on every step:
 *
 * - no console error or uncaught page error happened during the step;
 * - the next action the person needs is on screen or at most one screen of scrolling away (`next`);
 * - a number shown on more than one page has the same value everywhere (`remember` / `same`);
 * - the person never types in the URL bar: the only `page.goto` is `start` (a link they were sent, a bookmark);
 * - Back returns where they were (`go` clicks, checks the new page, goes Back, checks, goes Forward again).
 *
 * Every run prints a table (step, pass/fail, screenshot) and attaches it to the report. A failing step gets a
 * full-page screenshot under test-results/journeys/. A break we know about and have not fixed is an `open` row:
 * it is listed in the table and in docs/journeys.md, and does not fail the run.
 */

export type Profile = { persona: "engineer" | "manager" | "maintenance"; home_line_id?: string | null };
type Row = { n: number; step: string; status: "pass" | "FAIL" | "open"; note: string; shot: string };

const PERSONA_KEY = "cl.persona.v1";
const SHOT_DIR = join(__dirname, "..", "test-results", "journeys");
/** JOURNEY_SHOTS=1 also saves the step screenshots named in a spec (`shoot`) under docs/screenshots/144/. */
const DOC_SHOTS = process.env.JOURNEY_SHOTS === "1";
const DOC_SHOT_DIR = join(__dirname, "..", "..", "..", "docs", "screenshots", "144");

/** Console noise that is not an app error: the browser's own messages about features the mock build cannot use. */
const BENIGN = [/Failed to load resource: the server responded with a status of 404/, /Download the React DevTools/];

export class Journey {
  readonly rows: Row[] = [];
  private errors: string[] = [];
  private numbers = new Map<string, { value: string; where: string }>();
  private started = false;
  /**
   * After Back, wait until that page's heading is drawn before going Forward. The address changes first, and Forward
   * in between can leave the wrong page under the new address (brief 327). A journey turns it on for itself.
   */
  waitOnBack = false;
  readonly width: number;

  constructor(readonly page: Page, private info: TestInfo, readonly name: string) {
    this.width = page.viewportSize()?.width ?? 1440;
    page.on("console", (m) => {
      if (m.type() === "error" && !BENIGN.some((b) => b.test(m.text()))) this.errors.push(m.text().slice(0, 300));
    });
    page.on("pageerror", (e) => this.errors.push(`uncaught: ${e.message.slice(0, 300)}`));
  }

  get phone() { return this.width < 768; }
  private slug(s: string) { return s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 50); }

  /** Signs in "as" a persona the way the mock keeps it (localStorage, where the Workspace menu writes it), once per tab. */
  async as(profile: Profile) {
    await this.page.addInitScript(([k, v]) => {
      if (window.sessionStorage.getItem("cl.journey.seeded")) return;
      window.localStorage.setItem(k, v);
      window.sessionStorage.setItem("cl.journey.seeded", "1");
    }, [PERSONA_KEY, JSON.stringify({ ...profile, auto: true })] as const);   // auto: the starting persona, not a pick (brief 183: a pick opens the role's Home)
  }

  /** The one address the person is given (a bookmark, the link in an alert). Every later page is reached by clicking. */
  async start(path: string) {
    expect(this.started, "a journey opens one address; everything after is reached by clicking").toBe(false);
    this.started = true;
    await this.page.goto(path);
  }

  /** Runs one step and records it. A failing step is screenshotted and fails the test (later steps depend on it). */
  async step(step: string, fn: () => Promise<void>) {
    const n = this.rows.length + 1;
    const before = this.errors.length;
    try {
      await fn();
      const fresh = this.errors.slice(before);
      expect(fresh, `console errors during "${step}"`).toEqual([]);
      this.rows.push({ n: this.rows.length + 1, step, status: "pass", note: "", shot: "" });
    } catch (e) {
      const shot = join(SHOT_DIR, `${this.slug(this.name)}-${this.width}-${String(n).padStart(2, "0")}-${this.slug(step)}.png`);
      mkdirSync(SHOT_DIR, { recursive: true });
      await this.page.screenshot({ path: shot, fullPage: true }).catch(() => undefined);
      const msg = (e instanceof Error ? e.message : String(e)).split("\n").find((l) => l.trim()) ?? "";
      this.rows.push({ n: this.rows.length + 1, step, status: "FAIL", note: msg.slice(0, 160), shot });
      throw e;
    }
  }

  /** A known break, not fixed in this brief: listed in the table and in docs/journeys.md, never silently skipped. */
  open(step: string, why: string) {
    this.rows.push({ n: this.rows.length + 1, step, status: "open", note: why, shot: "" });
  }

  /**
   * The next action is visible, and at most one screen of scrolling below where the person is now.
   * `known`: a break already listed in docs/journeys.md; when it is still far, it is recorded as an open row instead.
   */
  async next(target: Locator, what = "the next action", known?: string) {
    await expect(target, `${what} is on the page`).toBeVisible();
    const { top, scroll, screen } = await target.evaluate((el) => ({
      top: el.getBoundingClientRect().top + window.scrollY, scroll: window.scrollY, screen: window.innerHeight,
    }));
    const far = top - scroll;
    const msg = `${what} is within one screen of scrolling (${Math.round(far)}px below, screen ${screen}px)`;
    if (known && far >= 2 * screen) { this.open(`${what} is ${Math.round(far)}px below at ${this.width}px`, known); return; }
    expect(far, msg).toBeLessThan(2 * screen);
  }

  /** Clicks a link or button that opens another page, then checks Back returns here and Forward comes back. */
  async go(target: Locator, url: RegExp, landed?: () => Promise<void>, known?: string) {
    await this.next(target, "the next action", known);
    const from = this.page.url();
    const heading = this.page.getByRole("heading", { level: 1 }).filter({ visible: true }).first();
    const title = this.waitOnBack && (await heading.count()) ? (await heading.innerText()).trim() : null;
    await target.click();
    await expect(this.page).toHaveURL(url);
    if (landed) await landed();
    const to = this.page.url();
    await this.page.goBack();
    await expect(this.page, "Back returns where you were").toHaveURL(from);
    if (title) await expect(heading, "Back shows the page you were on").toHaveText(title, { useInnerText: true });
    await this.page.goForward();
    await expect(this.page).toHaveURL(to);
    if (landed) await landed();
  }

  /**
   * Same number, same value: the first page that shows it sets it, every later page must agree.
   * `known`: a disagreement already listed in docs/journeys.md; while it lasts it is an open row instead of a failure.
   */
  remember(key: string, value: string, where: string, known?: string) {
    const v = value.trim();
    const had = this.numbers.get(key);
    const msg = `${key}: ${where} shows "${v}" but ${had?.where} showed "${had?.value}"`;
    if (had && known && v !== had.value) { this.open(msg, known); return; }
    if (had) expect(v, msg).toBe(had.value);
    else this.numbers.set(key, { value: v, where });
  }

  /** Brief 183: the one Role control in the sidebar (on a phone it opens the menu first). It opens that role's Home. */
  async switchRole(persona: "engineer" | "manager" | "maintenance") {
    if (this.phone) {
      await this.page.getByRole("navigation", { name: "Phone" }).getByRole("button", { name: /^(More|Menu)$/ })
        .or(this.page.getByRole("banner").getByRole("button", { name: /^(Open menu|Menu)$/ })).first().click();
    }
    await this.page.getByRole("combobox", { name: "Role" }).filter({ visible: true }).first().selectOption(persona);
    await expect(this.page).toHaveURL(/\/$/);
  }

  /**
   * A link in the app's sidebar, found by role and name only (never by position), so it survives the sidebar being
   * regrouped (brief 162: folding sections). On a phone it first opens the menu; when the link sits in a folded
   * section it opens the folded sections (disclosure buttons) until the link shows.
   */
  async sidebar(name: string | RegExp): Promise<Locator> {
    // The phone bar's More (not a page's own "More" menu, e.g. the line tabs').
    if (this.phone) {
      await this.page.getByRole("navigation", { name: "Phone" }).getByRole("button", { name: /^(More|Menu)$/ })
        .or(this.page.getByRole("banner").getByRole("button", { name: /^(Open menu|Menu)$/ })).first().click();
    }
    const nav = this.page.getByRole("navigation", { name: "Primary" });
    const link = nav.getByRole("link", { name }).filter({ visible: true }).first();
    await expect(nav).toBeVisible();
    if (await link.isVisible()) return link;
    const folded = nav.locator('button[aria-expanded="false"]');
    for (let i = await folded.count(); i > 0 && !(await link.isVisible()); i--) await folded.first().click();
    return link;
  }

  /** An item from a menu button (brief 143 moved page links into "More actions"): opens the menu, returns the item. */
  async fromMenu(button: Locator, item: string | RegExp): Promise<Locator> {
    await this.next(button, `the ${(await button.innerText()).trim() || "menu"} button`);
    await button.click();
    return this.page.getByRole("menuitem", { name: item });
  }

  /** A screenshot for the PR (JOURNEY_SHOTS=1), named after the journey, step and width. */
  async shoot(name: string) {
    if (!DOC_SHOTS) return;
    mkdirSync(DOC_SHOT_DIR, { recursive: true });
    await paint(this.page);
    await this.page.screenshot({ path: join(DOC_SHOT_DIR, `${this.slug(this.name)}-${name}-${this.width}.png`) });
  }

  /** The journey table: printed to the run log and attached to the report. */
  table(): string {
    const head = `Journey: ${this.name} @ ${this.width}px`;
    const lines = this.rows.map((r) => `${String(r.n).padStart(2)} | ${r.status.padEnd(4)} | ${r.step}${r.note ? ` — ${r.note}` : ""}${r.shot ? ` | ${r.shot}` : ""}`);
    return [head, " # | ok   | step", ...lines].join("\n");
  }

  async report() {
    const t = this.table();
    console.log(`\n${t}\n`);
    await this.info.attach(`journey-${this.slug(this.name)}-${this.width}`, { body: t, contentType: "text/plain" });
  }
}

/** The two widths every journey runs at: a desk and a phone. */
export const WIDTHS = [
  { width: 1440, height: 900 },
  { width: 390, height: 844 },
] as const;

/**
 * Wraps a journey body: sets the width, runs it, always prints the table (pass or fail).
 * Usage: `journey("Line owner's morning", async (j) => { ... })` inside a spec file.
 */
export function runJourney(page: Page, info: TestInfo, name: string, size: { width: number; height: number }) {
  return async (body: (j: Journey) => Promise<void>) => {
    await page.setViewportSize(size);
    const j = new Journey(page, info, name);
    try { await body(j); } finally { await j.report(); }
  };
}
