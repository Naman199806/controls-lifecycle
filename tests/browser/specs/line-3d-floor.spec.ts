import { expect, test, type Page } from "@playwright/test";
import { capable, open3d } from "../fixtures/line-3d";

/**
 * Brief 339: a concrete floor with shadows painted once, conveyors with belt and legs, only the surroundings the data
 * has, walls that fade, and light, dark and high contrast looks. Mock project (sample data).
 */
const view = (page: Page) => page.locator("[data-line-3d]");
const host = (page: Page) => page.locator("[data-line-3d] [data-shadows]");
const read = async (page: Page, name: string) => Number(await host(page).getAttribute(name));

test("floor @ 1440: 60 machines on a painted floor with belts, drawn only when something changes", async ({ page }) => {
  await capable(page);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await open3d(page, "/lines/line-a1/3d?sample=60");
  await expect(host(page)).toHaveAttribute("data-shadows", "painted");
  await expect(host(page)).toHaveAttribute("data-surrounds", "wall:1");
  await expect(host(page)).toHaveAttribute("data-belts", "59");
  await expect(view(page)).toHaveAttribute("data-look", "light");
  expect(Number(await view(page).getAttribute("data-draw-calls"))).toBeLessThanOrEqual(32);
  const frames = await view(page).getAttribute("data-frames");
  // Ninety screen refreshes later nothing has been drawn again.
  await page.evaluate(() => new Promise<void>((done) => {
    let left = 90;
    const tick = () => (--left ? requestAnimationFrame(tick) : done());
    requestAnimationFrame(tick);
  }));
  await expect(view(page)).toHaveAttribute("data-frames", frames!);
  expect(errors).toEqual([]);
});

test("floor @ 1440: aisles, guarding, doors and columns show only when the data has them", async ({ page }) => {
  await capable(page);
  await open3d(page, "/lines/line-a1/3d?sample=30&surround=1");
  await expect(host(page)).toHaveAttribute("data-surrounds", "aisle:1,column:3,door:1,guard:1,wall:1");
  expect(Number(await view(page).getAttribute("data-draw-calls"))).toBeLessThanOrEqual(36);
  // The floor plan behind a layout brings its walls.
  await open3d(page, "/lines/line-a1/3d?surround=1");
  await expect(host(page)).toHaveAttribute("data-surrounds", "aisle:1,column:3,door:1,guard:1,wall:2");
});

test("floor @ 1440: what stands between the camera and the line fades, and nothing does from above", async ({ page }) => {
  await capable(page);
  await open3d(page, "/lines/line-a1/3d?sample=60");
  await view(page).scrollIntoViewIfNeeded();
  await page.getByRole("button", { name: "Walk height" }).click();
  // Straight ahead is a gap between two machines; turned, a machine of the front row is in the way.
  await page.getByRole("button", { name: "Turn right" }).click();
  await page.getByRole("button", { name: "Turn right" }).click();
  await expect.poll(() => read(page, "data-faded")).toBeGreaterThan(0);
  await page.getByRole("button", { name: "Top view" }).click();
  await expect.poll(() => read(page, "data-faded")).toBe(0);
});

test("look @ 1440: follows the device, keeps a choice, and a floor TV bookmark wins", async ({ page }) => {
  await capable(page);
  await page.emulateMedia({ colorScheme: "dark" });
  await open3d(page, "/lines/line-a1/3d?sample=30");
  await expect(view(page)).toHaveAttribute("data-theme", "dark");
  await page.getByLabel("Look of the 3D view").selectOption("contrast");
  await expect(view(page)).toHaveAttribute("data-theme", "contrast");
  await expect(host(page)).toHaveAttribute("data-shadows", "none");
  await open3d(page, "/lines/line-a1/3d?sample=30");
  await expect(view(page)).toHaveAttribute("data-look", "contrast");
  await open3d(page, "/lines/line-a1/3d?sample=30&look=light");
  await expect(view(page)).toHaveAttribute("data-look", "light");
});

test("look @ 390: a weak device keeps the simple look, in the chosen colours, with no sideways scroll", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.addInitScript(() => Object.defineProperty(navigator, "deviceMemory", { value: 1 }));
  await open3d(page, "/lines/line-a1/3d?sample=30&look=dark");
  await expect(host(page)).toHaveAttribute("data-shadows", "none");
  await expect(host(page)).toHaveAttribute("data-belts", "0");
  await expect(view(page)).toHaveAttribute("data-theme", "dark");
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
});

test("floor TV @ 1440: the 2D map's TV view has a high contrast option", async ({ page }) => {
  await page.goto("/lines/line-a1/map?kiosk=1&look=contrast");
  await expect(page.locator("main[data-kiosk]")).toHaveAttribute("data-theme", "contrast");
});
