import { expect, test } from "@playwright/test";
import { medianOf, runnerSpeed, settle } from "../fixtures/perf-gate";

/**
 * Brief 315: a 60-machine line draws in under 500 ms in 2D, from the layout arriving to the first painted frame
 * (data-draw-ms). The median of 3 loads, in the perf project: alone on its runner, so it measures the page.
 */
const BUDGET_MS = 500;

test("2D: a 60-machine line draws in under 500 ms", async ({ page, browser }, info) => {
  const limit = BUDGET_MS * (await runnerSpeed(browser)).scale;
  const times: number[] = [];
  const map = page.locator("[data-line-map]");
  const load = async () => {
    await page.goto("/lines/line-a1/map?sample=60");
    await expect(map.locator("[data-machine]")).toHaveCount(60);
    await expect(map).toHaveAttribute("data-draw-ms", /\d+/);
    times.push(Number(await map.getAttribute("data-draw-ms")));
    return times[times.length - 1];
  };
  const median = await medianOf(load);
  info.annotations.push({ type: "draw-time", description: `${times.join(", ")} ms` });
  console.log(`2D draw, 60 machines: median ${median} ms of ${times.join(", ")}`);
  expect(await settle("2D draw", median, limit, () => medianOf(load))).toBeLessThan(limit);
});
