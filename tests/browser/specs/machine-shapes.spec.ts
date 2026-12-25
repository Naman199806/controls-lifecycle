import { expect, test, type Page } from "@playwright/test";
import { open3d } from "../fixtures/line-3d";

/**
 * Brief 338: a machine without its own model is a shape of its kind, not a coloured box. Mock project (sample data).
 * A weak device keeps plain blocks; the machine's card changes the shape and says who did.
 */
const host = "[data-line-3d] [data-shapes]";

/** CI draws WebGL in software, which the page rightly calls weak: answer as a capable device, to see the shapes. */
const capable = (page: Page) => page.addInitScript(() => {
  Object.defineProperty(navigator, "hardwareConcurrency", { get: () => 8 });
  Object.defineProperty(navigator, "deviceMemory", { get: () => 8 });
  const real = HTMLCanvasElement.prototype.getContext as (this: HTMLCanvasElement, ...a: unknown[]) => unknown;
  HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, kind: string, attributes?: Record<string, unknown>) {
    return real.call(this, kind, attributes && { ...attributes, failIfMajorPerformanceCaveat: false });
  } as typeof HTMLCanvasElement.prototype.getContext;
});

test("shapes @ 1440: each kind is drawn once per kind, unknown stays a block, and draw calls do not grow with the line", async ({ page }) => {
  await capable(page);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const calls: number[] = [];
  for (const n of [30, 60]) {
    await open3d(page, `/lines/line-a1/3d?sample=${n}`);
    await expect(page.locator(host)).toHaveAttribute("data-shapes", /^cabinet:/);
    const drawn = (await page.locator(host).getAttribute("data-shapes"))!.split(",");
    expect(drawn.map((d) => d.split(":")[0])).toEqual([
      "cabinet", "case_packer", "cnc", "conveyor", "filler", "gate", "generic", "labeller", "oven", "palletizer", "press",
      "robot", "table", "tank", "wrapper",
    ]);
    await expect(page.locator(host)).not.toHaveAttribute("data-blocks", "0");
    calls.push(Number(await page.locator("[data-line-3d]").getAttribute("data-draw-calls")));
  }
  expect(calls[1]).toBe(calls[0]);
  expect(calls[0]).toBeLessThanOrEqual(32);
  expect(errors).toEqual([]);
});

test("shapes @ 1440: the sample line's machines are read from their names, and its uploaded model wins", async ({ page }) => {
  await capable(page);
  await open3d(page, "/lines/line-a1/3d");
  await expect(page.locator("[data-line-3d]")).toHaveAttribute("data-models", "1");
  await expect(page.locator(host)).toHaveAttribute("data-shapes", "palletizer:1,press:1");
  await expect(page.locator(host)).toHaveAttribute("data-blocks", "0");
});

test("shapes @ 1440: a weak device that asks for 3D keeps plain blocks", async ({ page }) => {
  await page.addInitScript(() => Object.defineProperty(navigator, "deviceMemory", { value: 1 }));
  await open3d(page, "/lines/line-a1/3d?sample=30");
  await expect(page.locator(host)).toHaveAttribute("data-shapes", "");
  await expect(page.locator(host)).toHaveAttribute("data-blocks", "30");
});

for (const width of [390, 1440]) {
  test(`shape card @ ${width}: the suggestion is shown, a choice is saved with who and when, and can be given back`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/machines/mach-press");
    const field = page.locator("[data-model-card] [data-shape-field]");
    const select = field.getByLabel("Shape in the 3D view");
    await expect(select.locator("option:checked")).toHaveText("Suggested: capper or press");
    await expect(field.getByRole("status")).toContainText("Nobody has changed it.");
    await select.selectOption({ label: "Tank" });
    await expect(field.getByRole("status")).toContainText(/Chosen by Sample user on \w+ \d+, \d{4}\./);
    await select.selectOption({ index: 0 });
    await expect(field.getByRole("status")).toContainText("Given back to the suggestion by Sample user");
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  });
}
