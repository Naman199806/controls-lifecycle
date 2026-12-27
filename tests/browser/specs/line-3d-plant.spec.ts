import { expect, test, type Page } from "@playwright/test";
import { capable, open3d } from "../fixtures/line-3d";

/**
 * Brief 342: the line fills the picture and comes first; from the plant to one machine; parts a person placed; walking
 * without passing through; saved views; the floor TV. Mock project (sample data).
 */
const view = "[data-line-3d]";

/** How much of the picture's width and height the labelled machines span, by the middle of their boxes. */
async function span(page: Page) {
  const box = (await page.locator(view).boundingBox())!;
  const at = await page.locator(`${view} [data-machine]`).evaluateAll((all) => all.map((el) => el.getAttribute("data-at")!.split(",").map(Number)));
  const xs = at.map((p) => p[0]), ys = at.map((p) => p[1]);
  return { wide: (Math.max(...xs) - Math.min(...xs)) / box.width, tall: (Math.max(...ys) - Math.min(...ys)) / box.height, box };
}

/** Labels that cover the middle of the machine they name. */
const covering = (page: Page) => page.locator(`${view} [data-machine]`).evaluateAll((all) => all.filter((el) => {
  if (getComputedStyle(el).visibility === "hidden") return false;
  const [x, y] = el.getAttribute("data-at")!.split(",").map(Number);
  const own = el.getBoundingClientRect(), frame = el.closest("[data-line-3d]")!.getBoundingClientRect();
  return own.left - frame.left < x && own.right - frame.left > x && own.top - frame.top < y && own.bottom - frame.top > y;
}).map((el) => el.getAttribute("data-machine")));

for (const [width, height] of [[1440, 900], [390, 844]] as const) {
  test(`the line fills the picture and is the first thing on the page @ ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await capable(page);
    await open3d(page, "/lines/line-a1/3d?sample=12");
    // The whole line labels only what matters; an area labels every one of its machines.
    const got = await span(page);
    expect(got.box.y, "the drawing starts on the first screen").toBeLessThan(height - 200);
    await expect.poll(() => covering(page)).toEqual([]);
    const panel = (await page.locator("[data-motion-panel]").boundingBox())!;
    expect(panel.y, "the belt panel is under the drawing").toBeGreaterThan(got.box.y + got.box.height - 1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    // A line of 3 machines shows them all: they reach across the frame one way or the other.
    await open3d(page, "/lines/line-a1/3d");
    if (width > 600) await expect.poll(async () => (await span(page)).wide).toBeGreaterThan(0.45);
  });
}

test("a part is at a place only after a person taps it there, and stays until taken off", async ({ page }) => {
  await capable(page);
  await open3d(page, "/lines/line-a1/3d?machine=mach-filler");
  const card = page.locator('[data-close-up="mach-filler"]');
  await card.getByRole("button", { name: "Look closer" }).click();
  await expect(card.locator('[data-unplaced="BRG-6204"]')).toContainText("no place set");
  await expect(card.locator("[data-pin]")).toHaveCount(0);
  await card.getByRole("button", { name: "Place BRG-6204 on the machine" }).click();
  await card.getByLabel("Your name").fill("Sample tech");
  const picture = card.locator("[data-close-up-view]");
  await expect(picture.locator("canvas")).toBeVisible();
  await picture.scrollIntoViewIfNeeded();
  const box = (await picture.boundingBox())!;
  await page.mouse.click(box.x + box.width / 2, box.y + box.height * 0.55);
  await expect(card.locator('[data-placed="BRG-6204"]')).toContainText("Placed by Sample tech");
  await expect(card.locator('[data-pin="BRG-6204"]')).toBeVisible();
  await page.reload();
  await card.getByRole("button", { name: "Look closer" }).click();
  await expect(card.locator('[data-placed="BRG-6204"]')).toBeVisible();
  await card.getByRole("button", { name: "Take BRG-6204 off the machine" }).click();
  await expect(card.locator('[data-unplaced="BRG-6204"]')).toBeVisible();
});

test("walking stops at a machine instead of passing through it", async ({ page }) => {
  await capable(page);
  await open3d(page, "/lines/line-a1/3d?sample=60");
  await page.getByRole("button", { name: "Walk height" }).click();
  const camera = async () => (await page.locator(view).getAttribute("data-camera"))!.split(",").map(Number);
  await page.locator(view).focus();
  for (let i = 0; i < 80; i++) await page.keyboard.press("ArrowUp");
  const stopped = await camera();
  await page.keyboard.press("ArrowUp");
  await expect.poll(camera).toEqual(stopped);
  // The sample line is 37 m deep: eighty steps of 0.6 m would have crossed all of it.
  expect(stopped[2]).toBeGreaterThan(2);
});

test("a view is saved, shown again after a move, and removed", async ({ page }) => {
  await capable(page);
  await open3d(page, "/lines/line-a1/3d?sample=30");
  const camera = () => page.locator(view).getAttribute("data-camera");
  await page.getByRole("button", { name: "Zoom in" }).click();
  await page.locator("[data-saved-views] summary").click();
  await page.getByLabel("Name of this view").fill("Filler end");
  const saved = await camera();
  await page.getByRole("button", { name: "Save for me" }).click();
  await page.getByRole("button", { name: "Reset view" }).click();
  await expect.poll(camera).not.toBe(saved);
  await page.getByRole("list", { name: "Saved views" }).getByRole("button", { name: "Filler end", exact: true }).click();
  await expect.poll(camera).toBe(saved);
  await page.getByRole("button", { name: "Remove the view Filler end" }).click();
  await expect(page.getByRole("list", { name: "Saved views" }).getByRole("listitem")).toHaveCount(0);
});

test("the plant in 3D: 10 lines and 600 machines, a line opens on its own page and leads back", async ({ page }) => {
  await capable(page);
  await page.goto("/plants/plant-akron/map?view=3d&sample=600");
  const plant = page.locator("[data-plant-3d]");
  await expect(plant).toHaveAttribute("data-draw-ms", /\d+/, { timeout: 20_000 });
  await expect(plant.locator("[data-machines]")).toHaveAttribute("data-machines", "600");
  expect(Number(await plant.getAttribute("data-draw-calls"))).toBeLessThanOrEqual(6);
  await expect(plant.locator("[data-line]")).toHaveCount(10);
  await page.goto("/plants/plant-akron/map?view=3d");
  await plant.locator("[data-line]").first().click();
  await expect(page).toHaveURL(/\/lines\/[^/]+\/3d$/);
  await page.getByRole("link", { name: "Whole plant" }).click();
  await expect(page).toHaveURL(/\/plants\/plant-akron\/map\?view=3d$/);
  await page.getByRole("link", { name: "All plants" }).click();
  await expect(page.getByRole("list", { name: "Plants you can open" }).getByRole("link")).not.toHaveCount(0);
});

test("floor TV: the line on a full screen, turning between the views chosen", async ({ page }) => {
  await capable(page);
  await page.clock.install();
  await page.goto("/floor?v=tv&l=line-a1&sample=60");
  const tv = page.locator("[data-tv]");
  await expect(tv.locator(view)).toBeVisible();
  await expect(tv).toHaveAttribute("data-tv-showing", "line");
  await expect(tv.getByRole("button", { name: "Reset view" })).toHaveCount(0);
  await page.clock.fastForward(22_000);
  await page.clock.runFor(1_100);
  await expect(tv).not.toHaveAttribute("data-tv-showing", "line");
});
