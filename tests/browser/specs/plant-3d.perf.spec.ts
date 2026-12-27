import { writeFileSync, appendFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { runnerSpeed } from "../fixtures/perf-gate";

/**
 * Brief 342: a plant of 10 lines and 600 machines in 3D: time to first picture, frame times with the view moving on a
 * processor slowed 4x, and memory after it has stayed open (PLANT_MINUTES, 30 by hand; a short stay on CI).
 */
const MINUTES = Number(process.env.PLANT_MINUTES ?? 0.25);
const FIRST_MS = 6000, FRAME_MS = 100, GROWTH_MB = 40;

test("the plant in 3D: first picture, frame times and memory of 10 lines and 600 machines", async ({ page, browser }, info) => {
  test.setTimeout((MINUTES + 3) * 60_000);
  const { scale } = await runnerSpeed(browser);
  const session = await page.context().newCDPSession(page);
  const megabytes = async () => {
    await session.send("HeapProfiler.collectGarbage");
    return (await session.send("Runtime.getHeapUsage")).usedSize / 1e6;
  };
  const out = info.outputPath("plant-3d.txt");
  writeFileSync(out, "");
  const note = (line: string) => { console.log(line); appendFileSync(process.env.PLANT_LOG ?? out, `${line}\n`); };

  await page.goto("/plants/plant-akron/map?view=3d&sample=600");
  const plant = page.locator("[data-plant-3d]");
  await expect(plant).toHaveAttribute("data-draw-ms", /\d+/, { timeout: 30_000 });
  const first = await page.evaluate(() => Math.round(performance.now()));
  await expect(plant.locator("[data-machines]")).toHaveAttribute("data-machines", "600");
  note(`first picture ${first} ms after the page was asked for, ${await plant.getAttribute("data-draw-calls")} draw calls`);
  expect(first).toBeLessThan(FIRST_MS * scale);

  await session.send("Emulation.setCPUThrottlingRate", { rate: 4 });
  const gap = await plant.evaluate(async (el) => {
    const next = () => new Promise<number>((done) => requestAnimationFrame(done));
    const gaps: number[] = [];
    let last = await next();
    for (let i = 0; i < 40; i++) {
      el.dispatchEvent(new KeyboardEvent("keydown", { key: Math.floor(i / 3) % 2 ? "ArrowRight" : "ArrowLeft", bubbles: true }));
      const now = await next();
      gaps.push(now - last);
      last = now;
    }
    return gaps.sort((a, b) => a - b)[20];
  });
  await session.send("Emulation.setCPUThrottlingRate", { rate: 1 });
  note(`frame time, throttled 4x: ${gap.toFixed(1)} ms median`);
  expect(gap).toBeLessThan(FRAME_MS * scale);

  const start = await megabytes();
  note(`memory at the start: ${start.toFixed(1)} MB of page heap`);
  let now = start;
  for (let passed = 0; passed < MINUTES; passed += Math.min(1, MINUTES)) {
    // The stay is what is measured: the page is left open this long before memory is read again.
    const until = Date.now() + Math.min(1, MINUTES) * 60_000;
    await expect.poll(() => Date.now() >= until, { timeout: 90_000, intervals: [1000] }).toBe(true);
    await plant.press("ArrowLeft");
    now = await megabytes();
    note(`minute ${(passed + Math.min(1, MINUTES)).toFixed(2)}: ${now.toFixed(1)} MB`);
  }
  expect(now - start).toBeLessThan(GROWTH_MB);
});
