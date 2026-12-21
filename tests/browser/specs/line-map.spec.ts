import { expect, test } from "@playwright/test";

/**
 * Brief 310: the live line map, mock project (offline web build, sample data). Drawn to scale with a scale bar, every
 * machine coloured and worded by state, the card on hover and keyboard, a mouse click opens the machine, a floor TV has
 * no way out, a phone gets the list, and 60 machines are drawn inside 500 ms.
 */
const URL = "/lines/line-a1/map";
const map = '[data-line-map]';
const STATES = /Running|Stopped|Faulted|Starved|Blocked|Idle|No data/;

test.describe("line map @ 1440", () => {
  test("draws the floor with conveyors, scale bar and a worded state on every machine", async ({ page }) => {
    await page.goto(URL);
    await expect(page.getByRole("heading", { name: "Line map" })).toBeVisible();
    const machines = page.locator(`${map} [data-machine]`);
    await expect(machines.first()).toBeVisible();
    const count = await machines.count();
    expect(count).toBeGreaterThanOrEqual(3);
    for (let i = 0; i < count; i++) await expect(machines.nth(i)).toContainText(STATES);
    await expect(page.locator(`${map} [data-direction]`)).toHaveCount(count - 1);
    await expect(page.locator(`${map} [data-scale-bar]`)).toContainText(" m");
    await expect(page.locator(`${map} [data-constraint]`)).toHaveCount(1);
    await expect(page.locator(`${map} [data-constraint]`)).toContainText("Holding the line back");
    await expect(page.getByText("Active-period method, Roser")).toBeVisible();
    await expect(page.getByText("Sample data").first()).toBeVisible();
    await expect(page.getByRole("link", { name: "Line map", exact: true })).toBeVisible();
  });

  test("zoom changes the scale, fit restores it, dragging pans", async ({ page }) => {
    await page.goto(URL);
    const floor = page.locator(`${map} [data-background]`);
    await expect(floor).toBeVisible();
    const fitted = (await floor.boundingBox())!;
    await page.getByRole("button", { name: "Zoom in" }).click();
    expect((await floor.boundingBox())!.width).toBeGreaterThan(fitted.width * 1.1);
    await page.getByRole("button", { name: "Fit to screen" }).click();
    expect((await floor.boundingBox())!.width).toBeCloseTo(fitted.width, 0);
    // Drag from a spot inside the map and inside the window (the zoom click may have scrolled the page).
    await page.locator(map).evaluate((el) => el.scrollIntoView({ block: "center" }));
    const box = (await page.locator(map).boundingBox())!;
    const x = box.x + box.width / 2, y = box.y + box.height - 30;
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 100, y, { steps: 5 });
    await page.mouse.up();
    expect((await floor.boundingBox())!.x).toBeGreaterThan(fitted.x + 80);
  });

  test("hover and keyboard open the card; a click opens the machine page", async ({ page }) => {
    await page.goto(URL);
    const trigger = page.getByRole("button", { name: "Machine card: Filler PLC cell" });
    await trigger.hover();
    const card = page.locator('[data-machine-card="mach-filler"]');
    await expect(card).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(card).toBeHidden();
    await page.mouse.move(0, 0);
    await trigger.focus();
    await page.keyboard.press("Enter");
    await expect(card).toBeVisible();
    await page.keyboard.press("Escape");
    await trigger.click();
    await expect(page).toHaveURL(/\/machines\/mach-filler$/);
  });

  test("every machine is reached with Tab, and the map pans to the one in focus", async ({ page }) => {
    await page.goto(URL);
    await expect(page.locator(`${map} [data-machine] button`).first()).toBeVisible();
    const names = await page.locator(`${map} [data-machine] button`).evaluateAll((all) => all.map((b) => b.getAttribute("aria-label")));
    expect(names.length).toBeGreaterThanOrEqual(3);
    for (let i = 0; i < 8; i++) await page.getByRole("button", { name: "Zoom in" }).click();
    await page.locator(map).focus();
    for (const name of names) {
      await page.keyboard.press("Tab");
      await expect(page.getByRole("button", { name: name!, exact: true })).toBeFocused();
      await expect(page.getByRole("button", { name: name!, exact: true })).toBeInViewport();
    }
  });

  test("floor TV: the map with no navigation, links or buttons", async ({ page }) => {
    await page.goto(`${URL}?kiosk=1`);
    await expect(page.locator(`${map} [data-machine]`).first()).toBeVisible();
    await expect(page.locator("main[data-kiosk]")).toContainText("sample data");
    await expect(page.locator("main[data-kiosk]").getByRole("link")).toHaveCount(0);
    await expect(page.locator("main[data-kiosk]").getByRole("button")).toHaveCount(0);
    await expect(page.locator("[data-shell-chrome]").first()).toBeHidden();
  });

  test("60 machines: first draw under 500 ms", async ({ page }) => {
    await page.goto(`${URL}?sample=60`);
    await expect(page.locator(`${map} [data-machine]`)).toHaveCount(60);
    await expect(page.locator(map)).toHaveAttribute("data-draw-ms", /\d+/);
    expect(Number(await page.locator(map).getAttribute("data-draw-ms"))).toBeLessThan(500);
  });
});

test.describe("line map @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test("a phone gets the list with the same states and the card on tap, and nothing scrolls sideways", async ({ page }) => {
    await page.goto(URL);
    const list = page.getByRole("list", { name: "Machines in flow order" });
    await expect(list).toBeVisible();
    await expect(page.locator(map)).toHaveCount(0);
    for (const row of await list.getByRole("listitem").all()) await expect(row).toContainText(STATES);
    await expect(list.getByText("Holding the line back")).toHaveCount(1);
    await list.getByRole("button", { name: "Machine card: Filler PLC cell" }).tap();
    await expect(page.locator('[data-machine-card="mach-filler"]')).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  });
});
