import { expect, test } from "@playwright/test";
import { medianOf, runnerSpeed, settle } from "../fixtures/perf-gate";

/**
 * Brief 312: frame rate of the 3D line on a throttled profile (processor slowed 4x, WebGL in software on CI), 60
 * machines, the view moving every frame. The budget is for that worst case; a tablet with a graphics chip is far inside it.
 */
const FRAMES = 40;
const BUDGET_MS = 100; // median time between frames: at least 10 frames a second

test("3D: 60 machines stay above 10 frames a second with the processor slowed 4x", async ({ page, browser }, info) => {
  const limit = (BUDGET_MS) * (await runnerSpeed(browser)).scale;
  const session = await page.context().newCDPSession(page);
  await page.goto("/lines/line-a1/3d?sample=60");
  const anyway = page.getByRole("button", { name: "Show 3D anyway" });
  const region = page.locator("[data-line-3d]");
  await expect(anyway.or(region)).toBeVisible();
  if (await anyway.isVisible()) await anyway.click();
  await expect(region).toHaveAttribute("data-draw-ms", /\d+/, { timeout: 20_000 });
  await expect(page.locator("[data-strip] [data-tick]")).toHaveCount(60);
  // Only what needs someone is labelled on the whole line (brief 340): two stops and the machine holding it back.
  await expect(region.locator("[data-machine]")).toHaveCount(3);

  // Brief 341: the budget holds with product moving on the belts.
  await expect(region.locator("[data-travel]")).toHaveAttribute("data-motion", "moving");
  await session.send("Emulation.setCPUThrottlingRate", { rate: 4 });
  const spin = () => region.evaluate(async (el, frames) => {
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
  console.log(`3D frame time, throttled: ${result.median.toFixed(1)} ms median`);
  expect(result.drawn).toBeGreaterThanOrEqual(FRAMES / 2);
  expect(judged).toBeLessThan(limit);
});
