import { expect, test } from "@playwright/test";
import { median, runnerSpeed, settle } from "../fixtures/perf-gate";

/**
 * Brief 304, cheap hardware: the floor pages on a mid/low Android profile (4x slower CPU, slow 4G). The first tap, made
 * as soon as the page shows its content, is answered on screen within 200 ms (Event Timing "first-input": from the tap
 * to the next paint). Median of RUNS cold loads. Like perf-budget.spec.ts, strict only with PERF_STRICT=1 (its own CI
 * job); elsewhere the number is printed.
 */
const FIRST_INPUT_MS = 200;
const RUNS = Number(process.env.PERF_RUNS ?? 3);
/** Lighthouse's slow 4G: 150 ms round trip, 1.6 Mbit/s down, 750 kbit/s up. */
const SLOW_4G = { offline: false, latency: 150, downloadThroughput: (1.6 * 1024 * 1024) / 8, uploadThroughput: (750 * 1024) / 8 };
/** Page, and the content that says it is ready to be tapped. */
const PAGES: [string, string, string][] = [
  ["Floor home", "/floor", "main a[href]"],
  ["Rounds", "/floor/rounds", "[data-testid=due-round]"],
  ["My work", "/my-work", "[data-floor-mode] h1"],
  ["Capture", "/capture", "[data-floor-mode] h1"],
  ["Handover", "/lines/line-a1/handover", "[data-floor-mode] h1"],
];

declare global { interface Window { __firstInput: number | null } }

for (const [label, path, ready] of PAGES) {
  test(`${label}: first tap answered within ${FIRST_INPUT_MS} ms (4x CPU, slow 4G)`, async ({ page, browser }) => {
    test.setTimeout(150_000);
    test.skip(!!process.env.SKIP_PERF, "SKIP_PERF set");
    const limit = FIRST_INPUT_MS * (await runnerSpeed(browser)).scale;
    await page.goto(path); // warm the server
    const runs: number[] = [];
    const load = async () => {
      for (let i = 0; i < RUNS; i++) {
        const context = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, serviceWorkers: "block" });
        const fresh = await context.newPage();
        const cdp = await context.newCDPSession(fresh);
        await cdp.send("Emulation.setCPUThrottlingRate", { rate: 4 });
        await cdp.send("Network.emulateNetworkConditions", SLOW_4G);
        await fresh.addInitScript(() => {
          window.__firstInput = null;
          new PerformanceObserver((list) => { window.__firstInput ??= list.getEntries()[0]?.duration ?? null; }).observe({ type: "first-input", buffered: true });
        });
        await fresh.goto(path, { waitUntil: "commit" });
        await fresh.locator(ready).first().waitFor({ timeout: 60_000 });
        await fresh.touchscreen.tap(2, 420); // the page's edge: an input, without opening anything
        await fresh.waitForFunction(() => window.__firstInput !== null, null, { timeout: 30_000 });
        runs.push(await fresh.evaluate(() => window.__firstInput!));
        await context.close();
      }
      return median(runs.slice(-RUNS));
    };
    const first = await load();
    console.log(`${label}: first input ${first} ms (runs ${runs.join(", ")})`);
    if (process.env.PERF_STRICT) expect(await settle(label, first, limit, load)).toBeLessThan(limit);
  });
}
