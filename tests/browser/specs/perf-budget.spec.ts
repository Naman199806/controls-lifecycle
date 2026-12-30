import { expect, test } from "@playwright/test";
import { nearMiss, runnerSpeed, settle } from "../fixtures/perf-gate";

/**
 * Briefs 188 and 239: plant laptops are old. On a 4x throttled CPU (mock build) each busy page must show useful content
 * (its heading, inside <main>) within 1.5 s, settle (no placeholder left in <main>) within 3 s, and not jump while the
 * data arrives (CLS under 0.1). A failure prints the slowest requests.
 * Brief 348: on a slow runner every time budget grows with it (fixtures/perf-gate.ts); the layout-shift one does not.
 */
const USEFUL_MS = 1_500;
const SETTLED_MS = 3_000;
const MAX_CLS = 0.1;
const RUNS = Number(process.env.PERF_RUNS ?? 3);
const median = (xs: (number | null)[]) => { const v = xs.map((x) => x ?? Infinity).sort((p, q) => p - q); return v[Math.floor(v.length / 2)]; };
const PAGES: [string, string][] = [
  ["Sign in", "/login"],   // brief 384: the first page anyone sees
  ["Home", "/"],
  ["Me", "/me"],
  ["My lines", "/my-lines"],
  ["Plant hub", "/plant"],
  ["Line overview", "/lines/line-a1"],
  ["Tickets", "/tickets"],
  ["Results", "/lines/line-a1/kpis"],
  ["Work orders", "/work-orders"],
  ["Machines", "/machines"],
];
const SIZES = [
  { name: "1440", width: 1440, height: 900 },
  { name: "390", width: 390, height: 844 },
];

interface Perf { useful: number | null; settled: number | null; cls: number; shifts: string[] }
interface Run extends Perf { slowest: string[] }
declare global { interface Window { __perf: Perf } }

/** Runs in the page before any of its scripts: notes when the heading shows, when the placeholders go, and shifts. */
function watch() {
  const perf: Perf = { useful: null, settled: null, cls: 0, shifts: [] };
  window.__perf = perf;
  type Shift = PerformanceEntry & { value: number; hadRecentInput: boolean; sources?: { node?: Node; previousRect: DOMRectReadOnly; currentRect: DOMRectReadOnly }[] };
  const name = (n?: Node) => (n instanceof Element ? `${n.tagName.toLowerCase()}.${[...n.classList].slice(0, 4).join(".")} "${(n.textContent ?? "").trim().slice(0, 40)}"` : "(removed)");
  new PerformanceObserver((list) => {
    for (const e of list.getEntries() as Shift[]) {
      if (e.hadRecentInput) continue;
      perf.cls += e.value;
      if (e.value > 0.01) perf.shifts.push(`${e.value.toFixed(3)} at ${Math.round(e.startTime)} ms: ${(e.sources ?? []).map((s) => `${name(s.node)} y ${Math.round(s.previousRect.y)}>${Math.round(s.currentRect.y)} h ${Math.round(s.previousRect.height)}>${Math.round(s.currentRect.height)}`).join("; ")}`);
    }
  }).observe({ type: "layout-shift", buffered: true });
  const shown = (el: Element) => el.getClientRects().length > 0;
  const tick = () => {
    const main = document.querySelector("main");
    if (main) {
      if (perf.useful === null && [...main.querySelectorAll("h1, h2")].some((h) => shown(h) && h.textContent?.trim())) perf.useful = performance.now();
      if ([...main.querySelectorAll("[data-skeleton]")].some(shown)) perf.settled = null;
      else if (perf.useful !== null && perf.settled === null) perf.settled = performance.now();
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

for (const size of SIZES) {
  for (const [label, path] of PAGES) {
    test(`${label} within budget at ${size.name} (4x CPU)`, async ({ page, browser }) => {
      test.setTimeout(90_000);   // three measured loads
      test.skip(!!process.env.SKIP_PERF, "SKIP_PERF set");
      // Brief 245: this runs in its own CI job (one worker, nothing else on the runner) with PERF_STRICT=1, and each page
      // is measured RUNS times: the budget applies to the median. Elsewhere (a shared runner, a laptop) it is reported only.
      const strict = !!process.env.PERF_STRICT;
      const { scale } = await runnerSpeed(browser);
      const usefulMs = USEFUL_MS * scale, settledMs = SETTLED_MS * scale;
      // Warm the server once so we measure the page, not `next start` compiling a route.
      await page.goto(path);
      await page.waitForLoadState("load");
      const load = async () => {
        const runs: Run[] = [];
        for (let i = 0; i < RUNS; i++) {
          const context = await browser.newContext({ viewport: { width: size.width, height: size.height } });
          const fresh = await context.newPage();
          await (await context.newCDPSession(fresh)).send("Emulation.setCPUThrottlingRate", { rate: 4 });
          await fresh.addInitScript(watch);
          await fresh.goto(path, { waitUntil: "load" });
          await fresh.waitForFunction(() => window.__perf.settled !== null, null, { timeout: 10_000 }).catch(() => undefined);
          await fresh.waitForTimeout(500);   // late shifts still count
          const perf = await fresh.evaluate(() => window.__perf);
          const slowest = await fresh.evaluate(() => (performance.getEntriesByType("resource") as PerformanceResourceTiming[])
            .sort((x, y) => y.duration - x.duration).slice(0, 5)
            .map((r) => `${Math.round(r.duration)} ms (from ${Math.round(r.startTime)} ms) ${new URL(r.name).pathname}`));
          runs.push({ ...perf, slowest });
          await context.close();
        }
        return runs;
      };
      const runs = await load();
      const useful = median(runs.map((r) => r.useful));
      const settled = median(runs.map((r) => r.settled));
      const cls = Math.max(...runs.map((r) => r.cls));
      const worst = runs.reduce((w, r) => ((r.useful ?? Infinity) > (w.useful ?? Infinity) ? r : w));
      const report = `${label} @${size.name}: useful ${Number.isFinite(useful) ? Math.round(useful) : "never"} ms, settled ${Number.isFinite(settled) ? Math.round(settled) : "never"} ms (median of ${RUNS}; useful runs ${runs.map((r) => Math.round(r.useful ?? -1)).join("/")}), CLS ${cls.toFixed(3)}`;
      console.log(`PERF ${report}`);
      for (const s of worst.shifts) console.log(`SHIFT ${label} @${size.name} ${s}`);
      const detail = `${report}\nSlowest requests (slowest run):\n  ${worst.slowest.join("\n  ")}`;
      if (strict) {
        // a near miss on either number loads the page RUNS times again, once, for both
        let again: Run[] | null = null;
        const remeasure = async (key: "useful" | "settled") => median((again ??= await load()).map((r) => r[key]));
        const far = (useful > usefulMs && !nearMiss(useful, usefulMs)) || (settled > settledMs && !nearMiss(settled, settledMs));
        expect(far ? useful : await settle(`${label} useful`, useful, usefulMs, () => remeasure("useful")), detail).toBeLessThan(usefulMs);
        expect(far ? settled : await settle(`${label} settled`, settled, settledMs, () => remeasure("settled")), detail).toBeLessThan(settledMs);
      } else if (useful >= usefulMs || settled >= settledMs) {
        test.info().annotations.push({ type: "over-budget (not enforced here)", description: detail });
      }
      expect(cls, detail).toBeLessThan(MAX_CLS);   // layout shift does not depend on runner speed: always strict
    });
  }
}

/**
 * Brief 260: it has to feel instant. A status change shows in under 100 ms and a sidebar click paints the next page in
 * under 300 ms (the link was hovered first, which prefetches it). Measured in the page from the input event to the
 * next painted frame showing the result, on the real CPU (INSTANT_CPU_RATE=4 slows it), median of RUNS. Strict under PERF_STRICT.
 */
const STATUS_MS = 100;
const CLICK_MS = 300;
declare global { interface Window { __t0: number; __t1: number } }

function measure(done: "status" | "route") {
  window.__t0 = 0; window.__t1 = 0;
  const start = () => { if (!window.__t0) window.__t0 = performance.now(); };
  document.addEventListener(done === "status" ? "change" : "click", start, true);
  const tick = () => {
    if (window.__t0 && !window.__t1) {
      const ok = done === "status"
        ? document.body.textContent?.includes("Closed:")
        : location.pathname === "/tickets" && [...document.querySelectorAll("main h1, main h2")].some((h) => h.getClientRects().length > 0 && h.textContent?.trim());
      if (ok) requestAnimationFrame(() => requestAnimationFrame(() => { window.__t1 = performance.now(); }));   // the frame that shows it
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

for (const [label, budget, kind] of [["a status change", STATUS_MS, "status"], ["a sidebar click", CLICK_MS, "route"]] as const) {
  test(`${label} paints within ${budget} ms`, async ({ browser }) => {
    test.setTimeout(90_000);
    test.skip(!!process.env.SKIP_PERF, "SKIP_PERF set");
    const strict = !!process.env.PERF_STRICT;
    const { scale } = await runnerSpeed(browser);
    const limit = budget * scale;
    const load = async () => {
      const times: number[] = [];
      for (let i = 0; i < RUNS; i++) {
        const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
        const page = await context.newPage();
        await page.addInitScript(() => window.localStorage.setItem("cl.persona.v1", JSON.stringify({ persona: "engineer", home_line_id: "line-a1" })));
        await page.addInitScript(measure, kind);
        await page.goto(kind === "status" ? "/tickets/seed-8" : "/", { waitUntil: "load" });
        if (process.env.INSTANT_CPU_RATE) await (await context.newCDPSession(page)).send("Emulation.setCPUThrottlingRate", { rate: Number(process.env.INSTANT_CPU_RATE) });
        if (kind === "status") {
          await page.getByRole("combobox", { name: "Status", exact: true }).filter({ visible: true }).selectOption({ label: "Done" });
        } else {
          const link = page.locator('nav a[href="/tickets"]').filter({ visible: true }).first();
          await link.hover();
          await page.waitForTimeout(600);   // the prefetch a real hover has time for
          await link.click();
        }
        await page.waitForFunction(() => window.__t1 > 0, null, { timeout: 10_000 }).catch(() => undefined);
        times.push(await page.evaluate(() => (window.__t1 > 0 ? window.__t1 - window.__t0 : Infinity)));
        await context.close();
      }
        return times;
      };
    const times = await load();
    const ms = median(times);
    const report = `${label}: ${Number.isFinite(ms) ? Math.round(ms) : "never"} ms (median of ${RUNS}; runs ${times.map((t) => Math.round(t)).join("/")}), budget ${Math.round(limit)} ms`;
    console.log(`PERF ${report}`);
    if (strict) expect(await settle(label, ms, limit, async () => median(await load())), report).toBeLessThan(limit);
    else if (!(ms < limit)) test.info().annotations.push({ type: "over-budget (not enforced here)", description: report });
  });
}
