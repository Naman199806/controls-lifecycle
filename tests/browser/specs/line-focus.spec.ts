import { expect, test, type Page } from "@playwright/test";
import { open3d } from "../fixtures/line-3d";

/**
 * Brief 340: see the problem first, mock project (offline web build, sample data: ?sample=N draws a made-up line with two
 * stops, a queue behind one, machines with no data and one holding the line back). Labels never cover each other at any
 * size, the longest stop is two taps from opening the line, and everything is reached without the picture.
 */
const URL = "/lines/line-a1";
const SIZES = [
  { name: "390", width: 390, height: 844 }, { name: "768", width: 768, height: 1024 },
  { name: "1440", width: 1440, height: 900 }, { name: "TV", width: 1920, height: 1080 },
];
const LINES = [3, 12, 60, 200];
const SHOTS = process.env.SHOTS_DIR;

/** The labels on screen, and every pair of them that covers one another. */
function overlaps(page: Page) {
  return page.locator("[data-map-label]").evaluateAll((all) => {
    const shown = all.filter((el) => getComputedStyle(el).visibility === "visible")
      .map((el) => ({ text: el.textContent ?? "", box: el.getBoundingClientRect() }));
    const pairs: string[] = [];
    shown.forEach((a, i) => shown.slice(i + 1).forEach((b) => {
      const [p, q] = [a.box, b.box];
      if (p.left < q.right - 0.5 && q.left < p.right - 0.5 && p.top < q.bottom - 0.5 && q.top < p.bottom - 0.5) pairs.push(`${a.text} / ${b.text}`);
    }));
    return { shown: shown.length, pairs };
  });
}

async function clearLabels(page: Page) {
  await expect.poll(async () => (await overlaps(page)).shown).toBeGreaterThan(0);
  expect((await overlaps(page)).pairs).toEqual([]);
}

/** A picture for the pull request, with the line in the middle of the screen. */
async function shot(page: Page, name: string, on = "[data-line-3d]") {
  await page.locator(on).evaluate((el) => el.scrollIntoView({ block: "center" }));
  await page.screenshot({ path: `${SHOTS}/${name}.png` });
}

/** Waits for the camera or the map to stop. */
async function rest(page: Page) {
  let last = "";
  await expect.poll(async () => {
    const now = await page.locator("[data-map-label]").evaluateAll((all) => all.map((el) => (el as HTMLElement).style.transform).join());
    const same = now === last;
    last = now;
    return same;
  }, { intervals: [250] }).toBe(true);
}

for (const size of SIZES) {
  test.describe(`at ${size.name}`, () => {
    test.use({ viewport: { width: size.width, height: size.height }, hasTouch: size.width < 800 });

    for (const count of LINES) {
      test(`${count} machines: no label covers another, on the whole line or in an area`, async ({ page }) => {
        await open3d(page, `${URL}/3d?sample=${count}`);
        await expect(page.locator("[data-strip] [data-tick]")).toHaveCount(count);
        await rest(page);
        await clearLabels(page);
        if (SHOTS && count === 60 && (size.width === 390 || size.width === 1440)) {
          await shot(page, `3d-line-${size.name}`);
        }
        const areas = page.locator("[data-strip] [data-area] button");
        await expect(areas).toHaveCount(count <= 12 ? 0 : count === 60 ? 6 : 20);
        if (count > 12) {
          await areas.nth(count === 60 ? 3 : 10).click();
          await expect(page.locator("[data-line-view]")).toHaveAttribute("data-level", "area");
          await rest(page);
          await clearLabels(page);
          if (SHOTS && count === 60 && (size.width === 390 || size.width === 1440)) {
            await shot(page, `3d-area-${size.name}`);
          }
        }
        // The 2D map: the same areas, strip and list; a phone gets no drawing.
        await page.goto(`${URL}/map?sample=${count}`);
        await expect(page.locator("[data-strip] [data-tick]")).toHaveCount(count);
        expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
        if (size.width < 768) {
          await expect(page.locator("[data-line-map]")).toHaveCount(0);
          return;
        }
        await rest(page);
        await clearLabels(page);
        if (SHOTS && count === 60 && size.width === 1440) await shot(page, `2d-line-${size.name}`, "[data-line-map]");
      });
    }
  });
}

test("floor TV: the long line with its strip, clear labels and nothing to press", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.goto(`${URL}/map?sample=60&kiosk=1`);
  await expect(page.locator("[data-strip] [data-area]")).toHaveCount(6);
  await rest(page);
  await clearLabels(page);
  await expect(page.locator("main[data-kiosk]").getByRole("button")).toHaveCount(0);
});

for (const size of [SIZES[0], SIZES[2]]) {
  test(`journey at ${size.name}: from opening the line to the first step for the longest stop in two taps`, async ({ page }) => {
    await page.setViewportSize({ width: size.width, height: size.height });
    await open3d(page, `${URL}/3d?sample=60`);
    const needs = page.getByRole("list", { name: "Needs someone now" }).getByRole("button");
    await expect(needs).toHaveCount(2);
    await expect(needs.first()).toContainText("Film broke");
    await page.getByRole("button", { name: "Go to the problem" }).click(); // one tap
    const card = page.locator("[data-machine-card]");
    await expect(card.getByRole("region", { name: "What to do" })).toContainText("Thread the film again");
    await expect(card).toBeInViewport();
    await expect(page).toHaveURL(/machine=sample-56/);
    await rest(page);
    await clearLabels(page);
    if (SHOTS) await shot(page, `3d-machine-${size.name}`);
    await page.getByRole("button", { name: "Next problem" }).click();
    await expect(card.getByRole("region", { name: "What to do" })).toContainText("spare reel");
    await page.goBack();
    await expect(page).toHaveURL(/machine=sample-56/);
    await page.getByRole("button", { name: "Whole line" }).click();
    await expect(page.locator("[data-line-view]")).toHaveAttribute("data-level", "line");
  });
}

test("on the whole line only areas, stops and the constraint are labelled; no data is counted and never looks running", async ({ page }) => {
  await open3d(page, `${URL}/3d?sample=60`);
  await expect(page.locator("[data-line-3d] [data-machine]")).toHaveCount(3);
  await expect(page.locator('[data-line-3d] [data-map-label^="a:"]')).toHaveCount(6);
  await expect(page.locator("[data-strip]")).toContainText("no data");
  await expect(page.locator('[data-strip] [data-tick="nodata"]')).toHaveCount(3);
  await expect(page.locator("[data-strip] [data-holding]")).toHaveCount(1);
});

test("keyboard without the canvas: areas, the area's machines, Find a machine, and a link that opens the same place", async ({ page }) => {
  await page.goto(`${URL}/map?sample=60`);
  const second = page.locator('[data-strip] [data-area="a2"] button');
  await second.focus();
  await page.keyboard.press("Enter");
  await expect(second).toHaveAttribute("aria-pressed", "true");
  await expect(page).toHaveURL(/area=a2/);
  const rows = page.getByRole("list", { name: "Machines in Area 2" }).getByRole("button");
  expect(await rows.count()).toBeGreaterThanOrEqual(4);
  await rows.first().focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("[data-machine-card]")).toBeFocused();
  const address = page.url();
  await page.getByRole("searchbox", { name: "Find a machine" }).fill("machine 47");
  await page.getByRole("list", { name: "Machines found" }).getByRole("button").click();
  await expect(page.locator('[data-machine-card="sample-47"]')).toBeVisible();
  await page.goto(address);
  await expect(page.locator("[data-line-view]")).toHaveAttribute("data-level", "machine");
});

test("reduced motion: the camera is there at once", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await open3d(page, `${URL}/3d?sample=60`);
  const view = page.locator("[data-line-3d]");
  const frames = Number(await view.getAttribute("data-frames"));
  const before = await view.getAttribute("data-camera");
  await page.getByRole("button", { name: "Go to the problem" }).click();
  await expect(view).not.toHaveAttribute("data-camera", before!);
  await rest(page);
  expect(Number(await view.getAttribute("data-frames")) - frames).toBeLessThanOrEqual(3);
});

test("the line owner renames an area, moves a machine and approves; it is there after a reload", async ({ page }) => {
  await page.goto(`${URL}/map?sample=60`);
  await expect(page.locator("[data-areas-status]")).toContainText("not yet approved");
  await page.getByRole("button", { name: "Edit areas" }).click();
  await page.getByRole("textbox", { name: "Name of area 1" }).fill("Filling");
  await page.getByRole("combobox", { name: "Area of Sample machine 3", exact: true }).selectOption({ label: "Area 2" });
  await page.getByRole("button", { name: "Approve areas" }).click();
  await expect(page.locator("[data-areas-status]")).toContainText("Areas approved");
  await page.reload();
  await expect(page.locator('[data-strip] [data-area="a1"]')).toContainText("Filling");
  await page.locator('[data-strip] [data-area="a2"] button').click();
  await expect(page.getByRole("list", { name: "Machines in Area 2" })).toContainText("Sample machine 3");
});
