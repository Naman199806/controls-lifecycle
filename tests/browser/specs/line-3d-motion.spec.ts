import { expect, test, type Page } from "@playwright/test";
import { capable, open3d } from "../fixtures/line-3d";

/**
 * Brief 341: product on the belts moves at the measured rate and only then, mock project (sample readings). The stage
 * reports how far each belt has moved (`data-travel`), which is what the drawn rate is worked out from.
 */
const URL = "/lines/line-a1/3d?sample=5";
const stage = (page: Page) => page.locator("[data-line-3d] [data-travel]");
const panel = (page: Page) => page.locator("[data-motion-panel]");

async function travel(page: Page) {
  const [at, rows] = (await stage(page).getAttribute("data-travel"))!.split("|");
  return { at: Number(at), metres: new Map(rows.split(",").filter(Boolean).map((r) => { const [id, m] = r.split(":"); return [id, Number(m)]; })) };
}
/** A window to measure over, counted on the page's own drawing clock: "nothing moved" needs a stretch to look at. */
const watch = (page: Page, ms: number) => page.evaluate((length) => new Promise<void>((done) => {
  const from = performance.now();
  const frame = (now: number) => (now - from >= length ? done() : void requestAnimationFrame(frame));
  requestAnimationFrame(frame);
}), ms);
/** Read twice, a second apart. */
async function stands(page: Page) {
  await expect(stage(page)).toHaveAttribute("data-motion", "still");
  const before = [...(await travel(page)).metres];
  await watch(page, 1000);
  expect([...(await travel(page)).metres]).toEqual(before);
}

test.describe("belts in 3D", () => {
  test.beforeEach(async ({ page }) => capable(page));

  test("they move at the measured rate, within 2 percent", async ({ page }) => {
    await open3d(page, URL);
    await expect(stage(page)).toHaveAttribute("data-motion", "moving");
    await expect(panel(page).locator("[data-rates]")).toContainText("Measured good parts a minute");
    await expect.poll(async () => [...(await travel(page)).metres.values()].some((m) => m > 0)).toBe(true);
    const spacing = Number(await stage(page).getAttribute("data-spacing")), each = Number(await stage(page).getAttribute("data-each"));
    const from = await travel(page);
    await expect.poll(async () => (await travel(page)).at - from.at, { timeout: 20_000 }).toBeGreaterThanOrEqual(6000);
    const to = await travel(page);
    let moving = 0;
    for (const [id, metres] of to.metres) {
      const moved = metres - (from.metres.get(id) ?? 0);
      if (moved <= 0) continue;
      moving++;
      const feeder = Number(id.replace("link-", ""));
      const rate = 92 + (feeder % 3) * 4; // motion-mock's sample rate
      const drawn = (moved / spacing) * each / ((to.at - from.at) / 60_000);
      expect(Math.abs(drawn - rate) / rate, `${id}: ${drawn.toFixed(1)} a minute drawn, ${rate} measured`).toBeLessThanOrEqual(0.02);
    }
    expect(moving).toBeGreaterThan(0);
  });

  test("a machine with no counter is named, and nothing is drawn moving after it", async ({ page }) => {
    await open3d(page, URL);
    await expect(panel(page).locator("[data-still]")).toContainText("No good-part counter mapped: Sample machine 4");
    await expect.poll(async () => (await travel(page)).metres.get("link-3") ?? 0).toBe(0);
  });

  test("Pause stops them and Move starts them again", async ({ page }) => {
    await open3d(page, URL);
    await panel(page).getByRole("button", { name: "Pause belts" }).click();
    await expect(panel(page)).toContainText("The belts are paused.");
    await stands(page);
    await panel(page).getByRole("button", { name: "Move belts" }).click();
    await expect(stage(page)).toHaveAttribute("data-motion", "moving");
  });

  test("with reduced motion everything stands and the rates are in words", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await open3d(page, URL);
    await expect(panel(page)).toContainText("reduced motion");
    await expect(panel(page).locator("[data-rates]")).toContainText("Sample machine 1 92");
    await stands(page);
  });

  test("a hidden tab stops them", async ({ page }) => {
    await open3d(page, URL);
    await expect(stage(page)).toHaveAttribute("data-motion", "moving");
    await page.evaluate(() => {
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await watch(page, 300);
    const before = [...(await travel(page)).metres];
    await watch(page, 1000);
    expect([...(await travel(page)).metres]).toEqual(before);
  });

  test("a shift replays: still when paused, moving when played, jump to the next stop and see how it spread", async ({ page }) => {
    await open3d(page, URL);
    await page.getByRole("button", { name: "Replay a shift" }).click();
    await expect(panel(page)).toContainText("The replay is paused");
    await stands(page);
    const clock = page.locator("[data-replay-time]");
    const start = await clock.textContent();
    await page.getByRole("button", { name: "Jump to the next stop" }).click();
    await expect(clock).not.toHaveText(start!);
    await expect(page.locator("[data-spread]")).toContainText("How the stop of");
    await expect(page.locator("[data-spread] li").first()).toContainText(/starved|blocked/);
    await page.getByLabel("Replay speed").selectOption("10");
    await page.getByRole("button", { name: "Play", exact: true }).click();
    await expect(stage(page)).toHaveAttribute("data-motion", "moving");
    await page.getByRole("button", { name: "Pause", exact: true }).click();
    await expect(stage(page)).toHaveAttribute("data-motion", "still");
  });
});
