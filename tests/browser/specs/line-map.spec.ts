import { expect, test } from "@playwright/test";

/**
 * Brief 310: the live line map, mock project (offline web build, sample data). Drawn to scale with a scale bar, every
 * machine coloured and worded by state, the card on hover and keyboard, a mouse click opens the machine, a floor TV has
 * no way out, a phone gets the list. The 60-machine draw
 * budget is line-map.perf.spec.ts.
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
    await expect(page.locator(`${map} [data-constraint]`)).toContainText("holding the line back");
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

  test("click and keyboard show the machine's card beside the map; Back closes it", async ({ page }) => {
    await page.goto(URL);
    const trigger = page.locator(map).getByRole("button", { name: "Machine card: Filler PLC cell" });
    const card = page.locator('[data-machine-card="mach-filler"]');
    await trigger.click();
    await expect(card.getByRole("region", { name: "Current stop" })).toBeVisible();
    await expect(page).toHaveURL(/machine=mach-filler/);
    await page.goBack();
    await expect(card).toHaveCount(0);
    await trigger.focus();
    await page.keyboard.press("Enter");
    await expect(card).toBeVisible();
    await card.getByRole("link", { name: "Open the machine page" }).click();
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
      await expect(page.locator(map).getByRole("button", { name: name!, exact: true })).toBeFocused();
      await expect(page.locator(map).getByRole("button", { name: name!, exact: true })).toBeInViewport();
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

// Brief 344: fix it from the map. ?sample=14 has two stops: "Film broke" (fixed before) and "Label reel empty" (never).
const LONG = `${URL}?sample=14`;
const SHOTS = process.env.SHOTS_DIR;

for (const size of [{ width: 390, height: 844 }, { width: 768, height: 1024 }, { width: 1440, height: 900 }]) {
  test.describe(`fix it from the map @ ${size.width}`, () => {
    test.use({ viewport: size, hasTouch: size.width < 800 });

    test("what fixed it, the part, what to do first; on it is seen on the floor TV; closed with the cause", async ({ page }) => {
      await page.goto(LONG);
      await page.getByRole("list", { name: "Needs someone now" }).getByRole("button").filter({ hasText: "Film broke" }).click();
      const card = page.locator("[data-fix-card]");
      await expect(card.getByRole("region", { name: "What fixed it last time" })).toContainText("3 times");
      await expect(card.getByRole("region", { name: "Part used last time" })).toContainText("Cage A2");
      await expect(card.getByRole("region", { name: "What to do" })).toContainText("Thread the film again");

      await card.getByLabel(/Your name/).or(card.getByRole("button", { name: "I'm on it" })).first().waitFor();
      await card.getByRole("button", { name: "I'm on it" }).click();
      await card.getByLabel(/Your name/).fill("Ana");
      expect((await card.getByRole("button", { name: "I'm on it" }).boundingBox())!.height).toBeGreaterThanOrEqual(56);
      await card.getByRole("button", { name: "I'm on it" }).click();
      await expect(card.getByTestId("on-it")).toContainText("On it: Ana");
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
      if (SHOTS) {
        await card.evaluate((el) => el.scrollIntoView({ block: "start" }));
        await page.screenshot({ path: `${SHOTS}/card-${size.width}.png` });
      }

      const tv = await page.context().newPage();
      await tv.goto(`${LONG}&kiosk=1`);
      await expect(tv.locator("main[data-kiosk]")).toContainText("On it: Ana");
      if (SHOTS) await tv.screenshot({ path: `${SHOTS}/tv-${size.width}.png` });
      await tv.close();

      await card.getByRole("button", { name: "Close it with the cause" }).click();
      const form = card.getByRole("form", { name: "Close it with the cause" });
      await form.getByRole("group", { name: "Pick the cause" }).getByRole("button").first().click();
      await form.getByLabel("What you did").fill("Threaded it and tightened the roller");
      const temporary = form.getByRole("button", { name: "Temporary", exact: true });      // brief 359: one tap
      await temporary.click();
      await expect(temporary).toHaveAttribute("aria-pressed", "true");
      if (SHOTS) {
        await form.evaluate((el) => el.scrollIntoView({ block: "start" }));
        await page.screenshot({ path: `${SHOTS}/close-${size.width}.png` });
      }
      await form.getByRole("button", { name: "Save the fix" }).click();
      await expect(card.getByRole("region", { name: "What fixed it last time" })).toContainText("Threaded it and tightened the roller");
      await expect(card.getByTestId("on-it")).toHaveCount(0);
    });
  });
}

test.describe("fix it from the map, by keyboard and with nothing on record", () => {
  test("says so, offers Ask and the manual page, and keeps what was typed", async ({ page }) => {
    await page.goto(LONG);
    await page.getByRole("list", { name: "Needs someone now" }).getByRole("button").filter({ hasText: "Label reel empty" }).press("Enter");
    const card = page.locator("[data-fix-card]");
    await expect(card).toContainText("No earlier fix is on record for this.");
    await expect(card.getByRole("button", { name: /^Ask Maintenance/ })).toBeVisible();
    await expect(card.getByRole("link", { name: "Open the manual, page 12" })).toBeVisible();
    await card.getByRole("button", { name: "Close it with the cause" }).press("Enter");
    await card.getByLabel(/Your name/).fill("Ana");
    await card.getByRole("button", { name: "Close it with the cause" }).press("Enter");
    await card.getByLabel("What you did").fill("Fitted the spare reel");
    await page.reload();
    await expect(card.getByLabel("What you did")).toHaveValue("Fitted the spare reel");
  });
});
