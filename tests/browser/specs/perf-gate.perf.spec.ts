import { expect, test, type Browser } from "@playwright/test";
import { drawScale, frameLimit, MAX_SCALE, REFERENCE_MS, settle, speedScale } from "../fixtures/perf-gate";

/**
 * Brief 348: the speed budgets grow with a slow runner (never below the budget, at most 1.6 times), and still catch a
 * real slowdown. The proof uses a test page whose heading shows after an exact time: at 90% of the runner's budget it
 * passes, made 30% slower it fails, whether the runner's fixed work said fast, slow or slower than the cap.
 */
const BUDGET_MS = 1_500;
const RUNNERS: [string, number][] = [["a fast", 0.8], ["a slow", 1.4], ["a very slow", 3]];

test("the budget follows the runner: never below itself, at most 1.6 times", () => {
  expect(speedScale(REFERENCE_MS * 0.5)).toBe(1);
  expect(speedScale(REFERENCE_MS)).toBe(1);
  expect(speedScale(REFERENCE_MS * 1.3)).toBeCloseTo(1.3);
  expect(speedScale(REFERENCE_MS * 5)).toBe(MAX_SCALE);
  expect(MAX_SCALE).toBe(1.6);
});

test("a 30 fps budget stays 30 fps until a runner is a quarter slower, then allows one more screen frame", () => {
  expect(frameLimit(1000 / 30, 1)).toBeCloseTo(34.33, 1);
  expect(frameLimit(1000 / 30, 1.2)).toBeCloseTo(34.33, 1);
  expect(frameLimit(1000 / 30, 1.29)).toBeCloseTo(51, 1);
  expect(frameLimit(1000 / 30, MAX_SCALE)).toBeCloseTo(51, 1);       // never two more
});

test("a 3D budget follows how fast the runner draws: 124 ms still has to hold 30 fps, 129 ms gets one more frame", () => {
  expect(frameLimit(1000 / 30, drawScale(78))).toBeCloseTo(34.33, 1);
  expect(frameLimit(1000 / 30, drawScale(124))).toBeCloseTo(34.33, 1);
  expect(frameLimit(1000 / 30, drawScale(129))).toBeCloseTo(51, 1);
  expect(frameLimit(1000 / 30, drawScale(900))).toBeCloseTo(51, 1);      // never two more
  expect(drawScale(null)).toBe(1);
});

/** Loads the test page and returns when its heading showed, in ms from navigation. */
async function load(browser: Browser, ms: number) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await page.route("http://perf.test/", (route) => route.fulfill({
    contentType: "text/html",
    body: `<!doctype html><main></main><script>
      while (performance.now() < ${ms}) { /* the page's own work */ }
      document.querySelector("main").innerHTML = "<h1>Sample page</h1>";
      window.__useful = performance.now();
    </script>`,
  }));
  await page.goto("http://perf.test/");
  const useful = await page.evaluate(() => (window as unknown as { __useful: number }).__useful);
  await context.close();
  return useful;
}

for (const [runner, work] of RUNNERS) {
  test(`a page made 30 percent slower fails on ${runner} runner`, async ({ browser }) => {
    const limit = BUDGET_MS * speedScale(REFERENCE_MS * work);
    const judged = async (label: string, ms: number) => {
      const measure = () => load(browser, ms);
      return settle(label, await measure(), limit, measure);
    };
    const usual = await judged(`${runner} runner, test page`, limit * 0.9);
    const slower = await judged(`${runner} runner, test page 30% slower`, limit * 0.9 * 1.3);
    console.log(`PERF proof, ${runner} runner: ${Math.round(usual)} ms passes, ${Math.round(slower)} ms fails (limit ${Math.round(limit)} ms)`);
    expect(usual).toBeLessThan(limit);
    expect(slower).toBeGreaterThanOrEqual(limit);
  });
}
