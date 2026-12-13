import { expect, test } from "@playwright/test";

/**
 * Brief 188: plant laptops are old. On a 4x throttled CPU, the five busiest pages must show first content
 * in under 1.5 s and finish loading (interactive) in under 3 s, at desktop and phone width (mock build).
 * "Results" is the line's KPI page until brief 184's Results route lands.
 */
const FIRST_CONTENT_MS = 1_500;
const INTERACTIVE_MS = 3_000;
const PAGES: [string, string][] = [
  ["Home", "/"],
  ["Line overview", "/lines/line-a1"],
  ["Results", "/lines/line-a1/kpis"],
  ["Work orders", "/work-orders"],
  ["Machines", "/machines"],
];
const SIZES = [
  { name: "1440", width: 1440, height: 900 },
  { name: "390", width: 390, height: 844 },
];

for (const size of SIZES) {
  for (const [label, path] of PAGES) {
    test(`${label} within budget at ${size.name} (4x CPU)`, async ({ page, browser }) => {
      test.skip(!!process.env.SKIP_PERF, "SKIP_PERF set");
      await page.setViewportSize({ width: size.width, height: size.height });
      // Warm the server and the disk cache once so we measure the page, not `next start` compiling a route.
      await page.goto(path);
      await page.waitForLoadState("load");
      const client = await page.context().newCDPSession(page);
      await client.send("Emulation.setCPUThrottlingRate", { rate: 4 });
      const fresh = await (await browser.newContext({ viewport: { width: size.width, height: size.height } })).newPage();
      const c2 = await fresh.context().newCDPSession(fresh);
      await c2.send("Emulation.setCPUThrottlingRate", { rate: 4 });
      await fresh.goto(path, { waitUntil: "load" });
      await expect(fresh.locator("main#main")).toBeVisible();
      const m = await fresh.evaluate(() => {
        const nav = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming;
        const fcp = performance.getEntriesByName("first-contentful-paint")[0]?.startTime ?? nav.domContentLoadedEventEnd;
        return { fcp, interactive: nav.loadEventEnd };
      });
      console.log(`PERF ${label} @${size.name}: first content ${Math.round(m.fcp)} ms, interactive ${Math.round(m.interactive)} ms`);
      expect(m.fcp, `${label} first content`).toBeLessThan(FIRST_CONTENT_MS);
      expect(m.interactive, `${label} interactive`).toBeLessThan(INTERACTIVE_MS);
      await fresh.context().close();
    });
  }
}
