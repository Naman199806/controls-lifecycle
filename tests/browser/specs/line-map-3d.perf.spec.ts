import { expect, test } from "@playwright/test";
import { frameLimit, drawingSpeed, medianOf, runnerSpeed, settle } from "../fixtures/perf-gate";
import { HAS_3D, NO_3D, open3d } from "../fixtures/line-3d";

/**
 * Brief 315: 3D holds 30 fps on a throttled tablet profile: a 1180x820 touch screen, the processor slowed 4x, 60
 * machines, the view moving every frame.
 */
const FRAMES = 60;
const BUDGET_MS = 1000 / 30;

test.use({ viewport: { width: 1180, height: 820 }, hasTouch: true });

test("3D: 60 machines hold 30 fps on a throttled tablet profile", async ({ page, browser }, info) => {
  test.skip(!HAS_3D, NO_3D);
  const limit = frameLimit(BUDGET_MS, Math.max((await runnerSpeed(browser)).scale, await drawingSpeed(browser)));
  const session = await page.context().newCDPSession(page);
  await open3d(page, "/lines/line-a1/3d?sample=60");
  const view = page.locator("[data-line-3d]");
  await expect(page.locator("[data-strip] [data-tick]")).toHaveCount(60);
  // Only what needs someone is labelled on the whole line (brief 340): two stops and the machine holding it back.
  await expect(view.locator("[data-machine]")).toHaveCount(3);
  // Brief 318: the count does not grow with the line. Brief 338 adds at most one call per kind of shape (15).
  await expect.poll(async () => Number(await view.getAttribute("data-draw-calls"))).toBeLessThanOrEqual(32);

  await session.send("Emulation.setCPUThrottlingRate", { rate: 4 });
  const spin = () => view.evaluate(async (el, frames) => {
    const next = () => new Promise<number>((done) => requestAnimationFrame(done));
    const before = Number((el as HTMLElement).dataset.frames);
    const gaps: number[] = [];
    let last = await next();
    // Three steps each way: the view moves every frame and the line stays on screen (brief 318).
    for (let i = 0; i < frames; i++) {
      el.dispatchEvent(new KeyboardEvent("keydown", { key: Math.floor(i / 3) % 2 ? "ArrowRight" : "ArrowLeft", bubbles: true }));
      const now = await next();
      gaps.push(now - last);
      last = now;
    }
    gaps.sort((a, b) => a - b);
    return { median: gaps[Math.floor(gaps.length / 2)], drawn: Number((el as HTMLElement).dataset.frames) - before };
  }, FRAMES);
  let drawn = 0;
  const run = async () => { const one = await spin(); drawn = one.drawn; return one.median; };
  const first = await medianOf(run);
  const judged = await settle("3D frame time", first, limit, () => medianOf(run));
  const result = { median: first, drawn };
  await session.send("Emulation.setCPUThrottlingRate", { rate: 1 });

  info.annotations.push({ type: "frame-time", description: `${result.median.toFixed(1)} ms median, ${result.drawn} frames drawn` });
  console.log(`3D frame time, throttled tablet: ${result.median.toFixed(1)} ms median, ${result.drawn} frames drawn`);
  expect(result.drawn).toBeGreaterThanOrEqual(FRAMES / 2);
  expect(judged).toBeLessThanOrEqual(limit); // +1 ms: a 60 Hz screen rounds 30 fps to 33.3 ms
});
