import type { BrowserContext, Page } from "@playwright/test";

/**
 * Brief 112: a crawl that follows every internal link and records anything a plant manager would
 * read as broken. Used by specs/audit-crawl.spec.ts; pure Playwright, no test runner state.
 */
export interface Finding {
  url: string;
  kind:
    | "console-error"
    | "page-error"
    | "http-error"
    | "not-found"
    | "bad-text"
    | "horizontal-scroll"
    | "empty-main"
    | "navigation-failed";
  detail: string;
}

/** Text that only shows up when a value failed to render. */
export const BAD_TEXT = [/\bundefined\b/, /\bNaN\b/, /\[object Object\]/, /Invalid Date/];

/** Links the crawl never follows: downloads, sign-out and anything that sends or deletes. */
const SKIP = [/\/logout\b/, /\/sign-?out\b/, /\.(pdf|csv|zip|png|jpe?g|svg|json|xml|l5x|md)$/i, /\/api\//, /\/download\b/];

/** Console noise from the browser itself, not from the app. */
const IGNORED_CONSOLE = [/Download the React DevTools/, /favicon\.ico/, /net::ERR_NETWORK_CHANGED/];

export function normalise(href: string, origin: string): string | undefined {
  let u: URL;
  try { u = new URL(href, origin); } catch { return undefined; }
  if (u.origin !== origin) return undefined;
  if (SKIP.some((re) => re.test(u.pathname))) return undefined;
  u.hash = "";
  return u.pathname + u.search;
}

export function badText(text: string): string | undefined {
  for (const re of BAD_TEXT) {
    const m = re.exec(text);
    if (m) {
      const at = Math.max(0, m.index - 40);
      return `${m[0]} in "…${text.slice(at, m.index + m[0].length + 40).replace(/\s+/g, " ")}…"`;
    }
  }
  return undefined;
}

/**
 * Brief 239: has <main> drawn anything of the page itself? Placeholders, screen-reader-only words and the tabs or
 * banners around a page do not count.
 */
export function mainRendered(): boolean {
  const main = document.querySelector("main");
  if (!main) return false;
  const skip = '[data-skeleton], .sr-only, nav, [role="status"]:has([data-skeleton])';
  const real = (el: Element | null) => !!el && !el.closest(skip) && el.getClientRects().length > 0;
  const texts = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
  for (let n = texts.nextNode(); n; n = texts.nextNode()) if (n.textContent?.trim() && real(n.parentElement)) return true;
  return [...main.querySelectorAll("img, svg, canvas, video, input, button")].some(real);
}

/** Checks one already-loaded page. Returns the internal links on it. */
export async function inspect(page: Page, url: string, findings: Finding[]): Promise<string[]> {
  const report = (kind: Finding["kind"], detail: string) => findings.push({ url, kind, detail });
  // A slow CI runner can measure a page before its first render (seen on /walkdown, /devices, /floor/labels):
  // give <main> up to 5 s to fill. A page that stays empty is still reported.
  const rendered = await page.waitForFunction(mainRendered, null, { timeout: 5_000 }).then(() => true, () => false);
  const state = await page.evaluate(() => {
    const main = document.querySelector("main");
    const doc = document.documentElement;
    const title = document.title;
    const h1 = document.querySelector("h1")?.textContent ?? "";
    // innerText skips <script>/<style> and hidden text; that is what a person reads.
    const text = (main ?? document.body).innerText;
    // The culprits: the outermost elements that stick out past the viewport with no clipping or
    // scrolling ancestor (anything inside overflow-x-auto scrolls on its own and is fine).
    const sticksOut = (el: Element) => el.getBoundingClientRect().right > doc.clientWidth + 1;
    // Contained: the nearest scrolling/clipping ancestor is itself inside the viewport. An absolutely
    // positioned element is only clipped by scrollers at or above its containing block (the sr-only bug).
    const contained = (el: HTMLElement) => {
      const start = getComputedStyle(el).position === "absolute" ? (el.offsetParent as HTMLElement | null) : el.parentElement;
      for (let p = start; p && p !== document.body; p = p.parentElement) {
        if (getComputedStyle(p).overflowX !== "visible") return !sticksOut(p);
      }
      return false;
    };
    const culprit = (el: HTMLElement) => sticksOut(el) && getComputedStyle(el).position !== "fixed" && !contained(el);
    const wide = doc.scrollWidth <= doc.clientWidth + 1 ? [] : [...document.querySelectorAll<HTMLElement>("body *")]
      .filter((el) => culprit(el) && !(el.parentElement && el.parentElement !== document.body && culprit(el.parentElement)))
      .slice(0, 3)
      .map((el) => {
        const cls = typeof el.className === "string" ? el.className.split(/\s+/).filter(Boolean).slice(0, 4).join(".") : "";
        const label = (el.getAttribute("aria-label") ?? el.textContent ?? "").trim().slice(0, 30);
        return `${el.tagName.toLowerCase()}${cls ? "." + cls : ""} "${label}"`;
      });
    return {
      hasMain: !!main,
      scrollWidth: doc.scrollWidth,
      clientWidth: doc.clientWidth,
      notFound: /^404\b/.test(title) || /could not be found/i.test(title) || /^404$/.test(h1.trim()),
      text,
      wide,
      links: [...document.querySelectorAll<HTMLAnchorElement>("a[href]")].map((a) => a.getAttribute("href") ?? ""),
    };
  });
  if (state.notFound) report("not-found", "Next.js 404 page");
  if (!rendered) report("empty-main", state.hasMain ? "<main> has no content after 5 s" : "no <main> element");
  if (state.scrollWidth > state.clientWidth + 1) {
    report("horizontal-scroll", `scrollWidth ${state.scrollWidth} > ${state.clientWidth}; widest: ${state.wide.join(", ")}`);
  }
  const bad = badText(state.text);
  if (bad) report("bad-text", bad);
  const origin = new URL(page.url()).origin;
  return state.links.map((h) => normalise(h, origin)).filter((u): u is string => !!u);
}

/** Wires listeners that record console errors, page errors and same-origin 4xx/5xx on a page. */
export function listen(page: Page, current: () => string, findings: Finding[]) {
  const origin = () => { try { return new URL(page.url()).origin; } catch { return ""; } };
  page.on("console", async (msg) => {
    if (msg.type() !== "error") return;
    const at = current();
    let text = msg.text();
    // Failed loads name their URL only in the location; React dev warnings put details in %s args.
    if (/^Failed to load resource/.test(text) && msg.location().url) text += ` ${msg.location().url}`;
    if (text.includes("%s")) {
      const args = await Promise.all(msg.args().slice(1).map((a) => a.jsonValue().catch(() => "?")));
      for (const a of args) text = text.replace("%s", String(a).slice(0, 80));
    }
    if (IGNORED_CONSOLE.some((re) => re.test(text))) return;
    findings.push({ url: at, kind: "console-error", detail: text.slice(0, 300) });
  });
  page.on("pageerror", (err) => findings.push({ url: current(), kind: "page-error", detail: String(err.message).slice(0, 300) }));
  page.on("response", (res) => {
    const status = res.status();
    if (status < 400) return;
    const u = new URL(res.url());
    // Live mode also records the API's own 4xx/5xx (LIVE_API_URL): that is where mock and API differ.
    const api = process.env.LIVE_API_URL && res.url().startsWith(process.env.LIVE_API_URL);
    if (u.origin !== origin() && !api) return;
    // A prefetch of a route that 404s also shows up as a not-found page when we visit it.
    findings.push({ url: current(), kind: "http-error", detail: `${status} ${u.pathname}${u.search}` });
  });
}

export interface CrawlOptions {
  seeds: string[];
  width: number;
  height?: number;
  concurrency?: number;
  /** Stop after this many pages (guards against link explosions). */
  maxPages?: number;
  /** Visit only paths that match (used by shards). */
  filter?: (path: string) => boolean;
}

export interface CrawlResult { visited: string[]; findings: Finding[] }

export async function crawl(context: BrowserContext, opts: CrawlOptions): Promise<CrawlResult> {
  const { width, height = 900, concurrency = 6, maxPages = 800, filter = () => true } = opts;
  const findings: Finding[] = [];
  const seen = new Set<string>();
  const queue: string[] = [];
  const push = (u: string) => { if (!seen.has(u) && filter(u) && seen.size < maxPages) { seen.add(u); queue.push(u); } };
  let active = 0;
  opts.seeds.forEach(push);

  const worker = async () => {
    const page = await context.newPage();
    await page.setViewportSize({ width, height });
    let current = "";
    listen(page, () => current, findings);
    for (;;) {
      if (!queue.length) {
        if (active === 0) break;
        await new Promise((r) => setTimeout(r, 50));
        continue;
      }
      const url = queue.shift()!;
      current = url;
      active++;
      try {
        const res = await page.goto(url, { waitUntil: "networkidle", timeout: 30_000 });
        if (res && res.status() >= 400 && res.status() !== 404) {
          findings.push({ url, kind: "http-error", detail: `${res.status()} document` });
        }
        const links = await inspect(page, url, findings);
        links.forEach(push);
      } catch (e) {
        findings.push({ url, kind: "navigation-failed", detail: String((e as Error).message).split("\n")[0] });
      } finally {
        active--;
      }
    }
    current = "";
    await page.close();
  };
  // A worker idles while others are still loading pages that may enqueue more links.
  await Promise.all(Array.from({ length: concurrency }, worker));
  return { visited: [...seen], findings: dedupe(findings) };
}

export function dedupe(findings: Finding[]): Finding[] {
  const key = (f: Finding) => `${f.url}|${f.kind}|${f.detail}`;
  const m = new Map<string, Finding>();
  for (const f of findings) m.set(key(f), f);
  return [...m.values()];
}

export function format(findings: { url: string; kind: string; detail: string }[]): string {
  return findings.map((f) => `${f.kind.padEnd(18)} ${f.url}  ${f.detail}`).join("\n");
}
