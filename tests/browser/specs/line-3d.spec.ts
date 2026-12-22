import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 312: the line in 3D, mock project (offline web build, sample data). A real WebGL canvas with the 2D map's states
 * and card, orbit, top and walk views, a sample machine model in place of its box, and the 2D map where 3D cannot run.
 */
const URL = "/lines/line-a1/3d";
const view = "[data-line-3d]";
const STATES = /Running|Stopped|Faulted|Starved|Blocked|Idle|No data/;

/** CI draws WebGL in software, which the page rightly calls slow: ask for 3D anyway, as a person could. */
async function open3d(page: Page, url = URL) {
  await page.goto(url);
  const anyway = page.getByRole("button", { name: "Show 3D anyway" });
  await expect(anyway.or(page.locator(view))).toBeVisible();
  if (await anyway.isVisible()) await anyway.click();
  await expect(page.locator(view)).toHaveAttribute("data-draw-ms", /\d+/, { timeout: 20_000 });
}

/** The middle of a machine's box on the screen, clear of its label. */
async function bodyOf(page: Page, machineId: string) {
  const label = page.locator(`${view} [data-machine="${machineId}"]`);
  const [x, y] = (await label.getAttribute("data-at"))!.split(",").map(Number);
  const box = (await page.locator(view).boundingBox())!;
  return { x: box.x + x, y: box.y + y };
}

test.describe("line 3D @ 1440", () => {
  test("WebGL canvas with every machine worded by state, the constraint marked, and a model in place of one box", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await open3d(page);
    await expect(page.getByRole("heading", { name: "Line in 3D" })).toBeVisible();
    await expect(page.locator(`${view} canvas`)).toBeVisible();
    const machines = page.locator(`${view} [data-machine]`);
    const count = await machines.count();
    expect(count).toBeGreaterThanOrEqual(3);
    for (let i = 0; i < count; i++) await expect(machines.nth(i)).toContainText(STATES);
    await expect(page.locator(`${view} [data-constraint]`)).toHaveCount(1);
    await expect(page.locator(view)).toHaveAttribute("data-models", "1");
    await expect(page.getByText("Active-period method, Roser")).toBeVisible();
    await expect(page.getByText("Sample data").first()).toBeVisible();
    await expect(page.getByRole("link", { name: "3D view", exact: true })).toBeVisible();
    expect(errors).toEqual([]);
  });

  test("orbit by dragging, top view, walk height with keys, and reset", async ({ page }) => {
    await open3d(page);
    const region = page.locator(view);
    const camera = async () => (await region.getAttribute("data-camera"))!.split(",").map(Number);
    const start = await camera();
    await region.evaluate((el) => el.scrollIntoView({ block: "center" }));
    const box = (await region.boundingBox())!;
    await page.mouse.move(box.x + 40, box.y + box.height - 40);
    await page.mouse.down();
    await page.mouse.move(box.x + 240, box.y + box.height - 40, { steps: 5 });
    await page.mouse.up();
    await expect.poll(camera).not.toEqual(start);

    await page.getByRole("button", { name: "Top view" }).click();
    await expect(region).toHaveAttribute("data-view", "top");
    await expect.poll(async () => (await camera())[1]).toBeGreaterThan(start[1]);

    await page.getByRole("button", { name: "Walk height" }).click();
    await expect.poll(async () => (await camera())[1]).toBe(1.7);
    const standing = await camera();
    await region.focus();
    await page.keyboard.press("ArrowUp");
    await expect.poll(async () => (await camera())[2]).toBeLessThan(standing[2]);
    await page.getByRole("button", { name: "Step back" }).click();
    await expect.poll(async () => (await camera())[2]).toBeCloseTo(standing[2], 0);

    await page.getByRole("button", { name: "Orbit view" }).click();
    await page.getByRole("button", { name: "Reset view" }).click();
    await expect.poll(camera).toEqual(start);
  });

  test("hovering the box or its label opens the card; a click on either opens the machine", async ({ page }) => {
    await open3d(page);
    await page.locator(view).evaluate((el) => el.scrollIntoView({ block: "center" }));
    const card = page.locator('[data-machine-card="mach-filler"]');
    const at = await bodyOf(page, "mach-filler");
    await page.mouse.move(at.x, at.y);
    await expect(card).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(card).toBeHidden();
    await page.getByRole("button", { name: "Machine card: Filler PLC cell" }).hover();
    await expect(card).toBeVisible();
    await page.keyboard.press("Escape");
    const again = await bodyOf(page, "mach-filler");
    await page.mouse.click(again.x, again.y);
    await expect(page).toHaveURL(/\/machines\/mach-filler$/);
  });

  test("every machine is reached with Tab, the camera turns to it, and Enter opens its card", async ({ page }) => {
    await open3d(page);
    const triggers = page.locator(`${view} [data-machine] button`);
    const names = await triggers.evaluateAll((all) => all.map((b) => b.getAttribute("aria-label")));
    for (let i = 0; i < 6; i++) await page.getByRole("button", { name: "Zoom in" }).click();
    await page.locator(view).focus();
    for (const name of names) {
      await page.keyboard.press("Tab");
      const trigger = page.getByRole("button", { name: name!, exact: true });
      await expect(trigger).toBeFocused();
      await expect(trigger.locator("xpath=..")).toHaveCSS("opacity", "1");
    }
    await page.keyboard.press("Enter");
    await expect(page.locator("[data-machine-card]")).toBeVisible();
  });

  test("the overlays mark each machine in 3D too", async ({ page }) => {
    await open3d(page);
    const count = await page.locator(`${view} [data-machine]`).count();
    const button = page.getByRole("button", { name: "Minutes lost", exact: true });
    await button.click();
    await expect(page.locator(`${view} [data-mark="heat"]`)).toHaveCount(count);
    await expect(page.locator(`${view} [data-mark="heat"]`).first()).toContainText(/min lost/);
    await button.click();
    await expect(page.locator(`${view} [data-mark="heat"]`)).toHaveCount(0);
  });

  test("three.js loads only for the 3D tab", async ({ page }) => {
    const scripts: Promise<string>[] = [];
    page.on("response", (r) => { if (r.url().endsWith(".js")) scripts.push(r.text().catch(() => "")); });
    const hasThree = async () => (await Promise.all(scripts)).some((s) => s.includes("WebGLRenderer"));
    await page.goto("/lines/line-a1/map");
    await expect(page.locator("[data-line-map] [data-machine]").first()).toBeVisible();
    expect(await hasThree()).toBe(false);
    await open3d(page);
    expect(await hasThree()).toBe(true);
  });

  test("without WebGL the 2D map is shown, with the reason", async ({ page }) => {
    await page.addInitScript(() => {
      const real = HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, kind: string, ...rest: unknown[]) {
        return kind.startsWith("webgl") ? null : (real as (...a: unknown[]) => unknown).call(this, kind, ...rest);
      } as typeof real;
    });
    await page.goto(URL);
    await expect(page.locator("[data-no-3d]")).toContainText("no WebGL");
    await expect(page.locator("[data-line-map] [data-machine]").first()).toBeVisible();
    await expect(page.locator(view)).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Show 3D anyway" })).toHaveCount(0);
  });

  test("a weak device gets the 2D map first and can still ask for 3D", async ({ page }) => {
    await page.addInitScript(() => Object.defineProperty(navigator, "deviceMemory", { value: 1 }));
    await page.goto(URL);
    await expect(page.locator("[data-line-map]")).toBeVisible();
    await expect(page.locator(view)).toHaveCount(0);
    await page.getByRole("button", { name: "Show 3D anyway" }).click();
    await expect(page.locator(`${view} canvas`)).toBeVisible();
    await expect(page.locator("[data-line-map]")).toHaveCount(0);
  });
});

test.describe("line 3D @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test("tapping a machine's label opens its card and nothing scrolls sideways", async ({ page }) => {
    await open3d(page);
    await page.getByRole("button", { name: "Machine card: Filler PLC cell" }).tap();
    await expect(page.locator('[data-machine-card="mach-filler"]')).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`${URL}$`));
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  });
});
