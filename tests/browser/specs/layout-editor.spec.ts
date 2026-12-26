import { expect, test, type Locator, type Page } from "@playwright/test";

/**
 * Briefs 311 and 349: the layout editor, mock project (offline web build, sample data). Drag, undo and redo, draw, connect,
 * checks while drawing, lengths, wheel and pinch, a tablet with a finger, autosave, publish and restore; view only on a
 * phone. The server's rules are tested with the API (brief 307).
 */
const URL = "/lines/line-a1/layout-editor";

const status = (page: Page) => page.getByTestId("save-status");
const canvas = (page: Page) => page.getByTestId("layout-canvas");
const item = (page: Page, name: string) => page.locator(`[data-testid="layout-canvas"] [data-item="${name}"]`);
const bar = (page: Page) => page.locator("[data-picked]");
const act = (page: Page, name: string) => bar(page).getByRole("button", { name, exact: true });
const publish = (page: Page) => page.getByRole("button", { name: "Publish", exact: true });
/** Publishing shows what will change first (brief 353). */
async function publishIt(page: Page) {
  await publish(page).click();
  await page.getByRole("button", { name: "Publish now" }).click();
}
const more = (page: Page) => page.getByRole("button", { name: "More", exact: true });
const left = async (l: Locator) => Number(await l.getAttribute("data-x"));
const viewBox = async (page: Page) => (await canvas(page).getAttribute("viewBox"))!.split(" ").map(Number);

async function open(page: Page, url = URL) {
  await page.goto(url);
  await expect(status(page)).toHaveText("Published version 1");
}

/** Drag from the middle of `target` by screen pixels. */
async function drag(page: Page, from: { x: number; y: number }, dx: number, dy: number) {
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(from.x + dx, from.y + dy, { steps: 5 });
  await page.mouse.up();
}

async function middle(l: Locator) {
  const b = (await l.boundingBox())!;
  return { x: b.x + b.width / 2, y: b.y + b.height / 2 };
}

/** The middle of an item's box, not of its box and name together. */
const centreOf = (page: Page, name: string) => middle(item(page, name).locator("polygon").last());

async function pick(page: Page, name: string) {
  const at = await centreOf(page, name);
  await page.mouse.click(at.x, at.y);
  await expect(page.getByRole("toolbar", { name: `Picked: ${name}` })).toBeVisible();
}

test("move a machine, undo and redo, publish the draft, then restore the first version", async ({ page }) => {
  await open(page);
  await expect(publish(page)).toBeDisabled();
  const filler = item(page, "Filler PLC cell");
  const before = await left(filler);
  await drag(page, await centreOf(page, "Filler PLC cell"), 0, -60);
  await expect(status(page)).toHaveText("Unsaved changes");
  await filler.focus();
  await page.keyboard.press("ArrowLeft");
  await expect.poll(() => left(filler)).toBe(before - 100);
  await page.keyboard.press("Control+z");
  await expect.poll(() => left(filler)).toBe(before);
  await page.getByRole("button", { name: "Redo" }).click();
  await expect.poll(() => left(filler)).toBe(before - 100);

  await publishIt(page);
  await expect(page.getByText("Version 2 is published.")).toBeVisible();
  await expect(status(page)).toHaveText("Published version 2");

  await more(page).click();
  await page.getByRole("button", { name: "Restore version 1" }).click();
  await expect(status(page)).toHaveText("Draft saved as version 3");
  await expect.poll(() => left(filler)).toBe(before);
});

test("the bar offers only what can be done: turn, size, numbers; drawing and pulling a belt; the draft autosaves", async ({ page }) => {
  await open(page);
  await expect(bar(page)).toHaveCount(0);
  const box = (await canvas(page).boundingBox())!;
  const low = { x: box.x + box.width * 0.2, y: box.y + box.height * 0.65 };
  await page.getByRole("button", { name: "Draw conveyor" }).click();
  await drag(page, low, 200, 0);
  await expect(item(page, "Conveyor 3")).toBeVisible();
  await expect(act(page, "Which machine")).toHaveCount(0);
  await page.getByRole("button", { name: "Draw zone" }).click();
  await drag(page, { x: low.x + 320, y: low.y }, 120, 60);
  await expect(item(page, "Zone 2")).toBeVisible();

  const links = canvas(page).locator("[data-link]");
  const had = await links.count();
  await page.keyboard.press("Escape");   // put the zone down
  await pick(page, "Palletizing robot");
  const dot = await middle(canvas(page).locator('[data-handle="belt"]').last());
  const filler = await centreOf(page, "Filler PLC cell");
  await drag(page, dot, filler.x - dot.x, filler.y - dot.y);
  await expect(links).toHaveCount(had + 1);

  await pick(page, "Cap press");
  await act(page, "Turn").click();
  await act(page, "Numbers").click();
  await expect(page.getByLabel("Rotation (degrees)")).toHaveValue("90");
  const width = page.getByLabel("Width", { exact: true });
  await width.fill("2600");
  await width.press("Enter");
  await expect(width).toHaveValue("2600");

  await expect(status(page)).toHaveText(/Draft saved as version \d+/, { timeout: 15_000 });
  await page.reload();
  await expect(item(page, "Conveyor 3")).toBeVisible();
  await expect(status(page)).toHaveText(/Draft saved as version \d+/);
});

test("overlaps show while drawing, stop publishing, and the check picks the machine", async ({ page }) => {
  await open(page);
  await pick(page, "Cap press");
  await act(page, "Numbers").click();
  const x = page.getByLabel("From left");
  await x.fill("2000");
  await x.press("Enter");
  const overlap = page.getByRole("button", { name: /overlap/ });
  await expect(overlap).toBeVisible();   // before any save
  await expect(publish(page)).toBeDisabled();
  await page.keyboard.press("Escape");
  await overlap.click();
  await expect(bar(page)).toBeVisible();
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(overlap).toHaveCount(0);
  await expect(publish(page)).toBeEnabled();
});

test("advice about the flow does not stop publishing; a belt's settings open by picking it", async ({ page }) => {
  await open(page);
  await expect(page.getByText("Nothing overlaps and the line is connected.")).toBeVisible();
  await expect(page.getByLabel(/^Link kind/)).toHaveCount(0);
  await pick(page, "Conveyor 2");
  const kind = page.getByLabel("Link kind, Cap press to Palletizing robot");
  await kind.selectOption("scrap");
  const buffer = page.getByLabel("Buffer in units, Cap press to Palletizing robot");
  await buffer.fill("40");
  await buffer.press("Enter");
  await expect(buffer).toHaveValue("40");
  await page.getByRole("button", { name: "Remove link Cap press to Palletizing robot" }).click();

  const advice = page.getByRole("button", { name: "Palletizing robot is not connected" });
  await expect(advice).toBeVisible();
  await expect(publish(page)).toBeEnabled();
  await advice.click();
  await expect(page.getByRole("toolbar", { name: "Picked: Palletizing robot" })).toBeVisible();

  await act(page, "Remove").click();
  await page.getByRole("button", { name: "Palletizing robot is not on the floor yet" }).click();
  await expect(page.getByRole("button", { name: "Place Palletizing robot" })).toBeFocused();
});

test("metres by default, feet and inches by the person's setting; typed lengths are understood", async ({ page }) => {
  await open(page);
  await expect(page.getByText("Floor 30 m by 12 m")).toBeVisible();
  await pick(page, "Cap press");
  await act(page, "Size").click();
  const width = page.getByLabel("Width", { exact: true });
  await expect(width).toHaveValue("2 m");
  await width.fill("7' 10");
  await width.press("Enter");
  await expect(width).toHaveValue("2.39 m");
  await width.fill("wide");
  await width.press("Enter");
  await expect(page.getByRole("alert").filter({ hasText: "Type a length" })).toBeVisible();
  await expect(width).toHaveValue("2.39 m");

  await more(page).click();
  await page.getByLabel("Lengths in").selectOption("ft");
  await expect(page.getByLabel("Floor width")).toHaveValue("98′ 5″");
  await expect(width).toHaveValue("7′ 10″");
  await width.fill("8 ft");
  await width.press("Enter");
  await expect(width).toHaveValue("8′");
  await page.reload();
  await expect(page.getByText("Floor 98′ 5″ by 39′ 4″")).toBeVisible();
});

test("a click selects without moving, and a typed value stays with its own item", async ({ page }) => {
  await open(page);
  await more(page).click();
  await page.getByLabel("Snap to grid").selectOption("1000");
  await page.getByRole("button", { name: "Close More" }).click();
  const press = item(page, "Cap press");
  const before = await left(press);
  await pick(page, "Cap press");
  await expect(status(page)).toHaveText("Published version 1");
  await act(page, "Numbers").click();
  await page.getByLabel("Name").fill("Capping press");
  await pick(page, "Filler PLC cell");
  await expect(item(page, "Capping press")).toBeVisible();
  await expect(page.getByLabel("Name")).toHaveValue("Filler PLC cell");
  expect(await left(item(page, "Capping press"))).toBe(before);
});

test("remove a machine, then place it by pressing it or by dragging it onto the floor", async ({ page }) => {
  await open(page);
  await item(page, "Cap press").focus();
  await page.keyboard.press("Delete");
  await expect(item(page, "Cap press")).toHaveCount(0);
  const place = page.getByRole("button", { name: "Place Cap press" });
  await place.click();
  await expect(item(page, "Cap press")).toBeVisible();
  await expect(page.getByRole("button", { name: /overlap/ })).toHaveCount(0);   // a free spot
  await act(page, "Remove").click();

  const from = await middle(place);
  const box = (await canvas(page).boundingBox())!;
  const to = { x: box.x + box.width * 0.8, y: box.y + box.height * 0.6 };
  await drag(page, from, to.x - from.x, to.y - from.y);
  await expect(item(page, "Cap press")).toHaveCount(1);
  const landed = await centreOf(page, "Cap press");
  expect(Math.abs(landed.x - to.x)).toBeLessThan(10);
  expect(Math.abs(landed.y - to.y)).toBeLessThan(10);
});

test("the wheel scrolls the page unless Ctrl is held or the drawing is in use; space-drag pans over a machine", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 600 });
  await open(page);
  const box = (await canvas(page).boundingBox())!;
  const empty = { x: box.x + box.width * 0.9, y: box.y + 40 };
  const whole = await viewBox(page);
  await page.mouse.move(empty.x, empty.y);
  await page.mouse.wheel(0, 200);
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
  expect(await viewBox(page)).toEqual(whole);
  await page.evaluate(() => window.scrollTo(0, 0));

  await page.keyboard.down("Control");
  await page.mouse.wheel(0, -100);
  await page.keyboard.up("Control");
  await expect.poll(async () => (await viewBox(page))[2]).toBeLessThan(whole[2]);
  await page.getByRole("button", { name: "Fit" }).click();

  await pick(page, "Cap press");   // the drawing is now in use
  const at = await viewBox(page), scrolled = await page.evaluate(() => window.scrollY);
  await page.mouse.wheel(0, 100);
  await expect.poll(async () => (await viewBox(page))[1]).toBeGreaterThan(at[1]);
  expect(await page.evaluate(() => window.scrollY)).toBe(scrolled);

  const before = await left(item(page, "Cap press"));
  const start = await viewBox(page);
  await page.keyboard.down("Space");
  await drag(page, await centreOf(page, "Cap press"), 100, 0);
  await page.keyboard.up("Space");
  await expect.poll(async () => (await viewBox(page))[0]).toBeLessThan(start[0]);
  expect(await left(item(page, "Cap press"))).toBe(before);
});

test("an empty floor offers three ways to start", async ({ page }) => {
  await page.addInitScript(() => {
    const at = "2026-01-05T06:00:00Z";
    const drawing = { units: "mm", width_mm: 30000, depth_mm: 12000, origin_x_mm: 0, origin_y_mm: 0, rotation_deg: 0, background: null, note: "Sample data", items: [], links: [] };
    if (!sessionStorage.getItem("cl.mock-layout.line-a1")) {
      sessionStorage.setItem("cl.mock-layout.line-a1", JSON.stringify([{ version: 1, status: "published", drawing, restored_from: null, at, publishedAt: at, order: 1 }]));
    }
  });
  await open(page);
  const start = page.getByRole("region", { name: "Start your floor" });
  await expect(start.getByRole("button", { name: "Upload a floor plan" })).toBeVisible();
  await expect(start.getByRole("link", { name: "Let Racklore draft it" })).toHaveAttribute("href", /\/draft-layout/);
  await start.getByRole("button", { name: "Drag machines onto it" }).click();
  await expect(start).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Place Filler PLC cell" })).toBeFocused();

  await page.reload();
  await start.getByRole("button", { name: "Upload a floor plan" }).click();
  await expect(page.getByLabel("Floor plan (DXF)")).toBeVisible();
});

test("a long line: 60 machines open connected, and the list is empty", async ({ page }) => {
  await open(page, `${URL}?sample=60`);
  await expect(canvas(page).locator('[data-kind="machine"]')).toHaveCount(60);
  await expect(page.getByText("All machines are on the floor.")).toBeVisible();
  await expect(page.getByRole("button", { name: /overlap|not connected|two parts/ })).toHaveCount(0);
});

test.describe("a tablet, with a finger", () => {
  test.use({ viewport: { width: 768, height: 1024 }, hasTouch: true });

  test("every control is 44 px, the handles stand off the machine, and it publishes", async ({ page }) => {
    await open(page);
    // Under 48 px on screen an item has no handles around it (brief 353): zoomed in once, it has them.
    await page.getByRole("button", { name: "Zoom in" }).tap();
    const at = await centreOf(page, "Cap press");
    await page.touchscreen.tap(at.x, at.y);
    await expect(bar(page)).toBeVisible();
    const controls = page.locator('[aria-label="Layout tools"] :is(button, a), [data-picked] button, [aria-label="Machines to place"] button, [aria-label="Floor"] button');
    for (const b of await controls.all()) expect((await b.boundingBox())?.height ?? 44).toBeGreaterThanOrEqual(43.5);
    for (const handle of ["rotate", "resize"]) {
      const target = (await canvas(page).locator(`[data-handle="${handle}"] circle`).first().boundingBox())!;
      expect(target.width).toBeGreaterThanOrEqual(43.5);
      const centre = { x: target.x + target.width / 2, y: target.y + target.height / 2 };
      const machine = (await item(page, "Cap press").locator("polygon").last().boundingBox())!;
      const inside = centre.x > machine.x && centre.x < machine.x + machine.width && centre.y > machine.y && centre.y < machine.y + machine.height;
      expect(inside).toBe(false);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768);
    await act(page, "Turn").tap();
    await publish(page).tap();
    await page.getByRole("button", { name: "Publish now" }).tap();
    await expect(page.getByText("Version 2 is published.")).toBeVisible();
  });

  test("two fingers zoom and move nothing", async ({ page }) => {
    await open(page);
    const before = await left(item(page, "Cap press"));
    const at = await centreOf(page, "Cap press");
    const whole = await viewBox(page);
    const cdp = await page.context().newCDPSession(page);
    const touch = (type: "touchStart" | "touchMove" | "touchEnd", gap: number) => cdp.send("Input.dispatchTouchEvent", {
      type, touchPoints: type === "touchEnd" ? [] : [{ x: at.x - gap, y: at.y, id: 1 }, { x: at.x + gap, y: at.y, id: 2 }],
    });
    await touch("touchStart", 30);
    await touch("touchMove", 60);
    await touch("touchMove", 90);
    await touch("touchEnd", 90);
    await expect.poll(async () => (await viewBox(page))[2]).toBeLessThan(whole[2] * 0.6);
    expect(await left(item(page, "Cap press"))).toBe(before);
  });
});

test("a phone shows the drawing without tools", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(URL);
  await expect(page.getByText("Editing needs a tablet or a computer.")).toBeVisible();
  await expect(item(page, "Filler PLC cell")).toBeVisible();
  await expect(page.getByRole("toolbar")).toHaveCount(0);
  await expect(publish(page)).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("import a floor plan: read, set the scale, match, and it opens as a draft with the plan behind it", async ({ page }) => {
  await open(page);
  await page.getByRole("button", { name: "Import floor plan" }).click();
  const file = page.getByLabel("Floor plan (DXF)");
  await file.setInputFiles({ name: "plan.dwg", mimeType: "application/octet-stream", buffer: Buffer.from("sample") });
  await expect(page.getByRole("alert").filter({ hasText: "ASCII DXF" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Read drawing" })).toBeDisabled();
  await file.setInputFiles({ name: "sample_plan.dxf", mimeType: "application/dxf", buffer: Buffer.from("sample") });
  await page.getByRole("button", { name: "Read drawing" }).click();
  await expect(page.getByRole("heading", { name: "What was read" })).toBeVisible();

  await page.getByRole("button", { name: "Set scale from two points" }).click();
  const drawing = page.getByTestId("import-drawing");
  const box = (await drawing.boundingBox())!;
  await drawing.click({ position: { x: box.width * 0.3, y: box.height / 2 } });
  await drawing.click({ position: { x: box.width * 0.7, y: box.height / 2 } });
  await page.getByLabel("Real distance between the two points (metres)").fill("24");
  await page.getByRole("button", { name: "Apply scale" }).click();
  await expect(page.getByRole("button", { name: "Use the drawing's scale" })).toBeVisible();
  await page.getByRole("button", { name: "Use the drawing's scale" }).click();

  await page.getByRole("button", { name: /Open in the editor with \d+ footprints/ }).click();
  await expect(status(page)).toHaveText("Draft saved as version 2");
  const plan = page.locator('[data-testid="layout-canvas"] [data-floor-plan]');
  await expect(plan).toHaveCount(1);
  await page.getByLabel("Show floor plan").uncheck();
  await expect(plan).toHaveCount(0);
  await page.getByLabel("Show floor plan").check();

  // Autosave writes over that draft instead of adding a version.
  await item(page, "Filler PLC cell").focus();
  await page.keyboard.press("ArrowRight");
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(status(page)).toHaveText("Draft saved as version 2");
  await expect(publish(page)).toBeEnabled();
});

test("a machine lands at its best known size with the source on it; a guess is counted until a person confirms it", async ({ page }) => {
  await open(page);
  const count = page.getByTestId("guess-count");
  await expect(count).toHaveCount(0);
  await item(page, "Palletizing robot").focus();
  await page.keyboard.press("Delete");
  const list = page.getByRole("region", { name: "Machines to place" });
  await expect(list.getByText("2 m × 1.5 m · guess")).toBeVisible();
  await list.getByRole("button", { name: "Place Palletizing robot" }).click();
  await expect(count).toHaveText("1 size is a guess");
  await expect(canvas(page).locator("[data-guess]")).toHaveCount(1);
  await page.keyboard.press("Escape");
  await count.click();
  await act(page, "Size is right").click();
  await expect(count).toHaveCount(0);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(count).toHaveText("1 size is a guess");
});

test("every machine shows its shape; floor parts are added from the list; Place all sets a row", async ({ page }) => {
  await open(page);
  await expect(canvas(page).locator("[data-look]").first()).toBeVisible();
  await page.getByRole("button", { name: "Add column" }).click();
  await expect(item(page, "Column 1")).toBeVisible();
  await expect(canvas(page).locator('[data-look="column"]')).toHaveCount(1);
  for (const name of ["Filler PLC cell", "Cap press"]) {
    await item(page, name).focus();
    await page.keyboard.press("Delete");
  }
  await page.getByRole("button", { name: "Place all" }).click();
  await expect(page.getByText("All machines are on the floor.")).toBeVisible();
  await expect(item(page, "Cap press")).toBeVisible();
});

test("copy from another line: machines are matched by name for a person to check", async ({ page }) => {
  await open(page);
  await page.getByRole("button", { name: "Copy from another line" }).click();
  const panel = page.getByRole("button", { name: "Close Copy from another line" });
  await expect(panel).toBeVisible();
  const pickLine = page.getByLabel("Line to copy");
  await pickLine.selectOption({ index: 1 });
  await expect(page.getByText(/\d+ of \d+ machines matched by name|no layout to copy/)).toBeVisible();
});
