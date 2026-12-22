import { expect, test, type Locator, type Page } from "@playwright/test";

/**
 * Brief 311: the layout editor, mock project (offline web build, sample data). Drag, undo and redo, draw, link, autosave,
 * publish and restore on a computer; view only on a phone. The server's rules are tested with the API (brief 307).
 */
const URL = "/lines/line-a1/layout-editor";

const status = (page: Page) => page.getByTestId("save-status");
const item = (page: Page, name: string) => page.locator(`[data-testid="layout-canvas"] [data-item="${name}"]`);
const left = async (l: Locator) => Number(await l.getAttribute("data-x"));

async function open(page: Page) {
  await page.goto(URL);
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

test("move a machine, undo and redo, then publish the draft", async ({ page }) => {
  await open(page);
  await expect(page.getByRole("button", { name: "Publish" })).toBeDisabled();
  const filler = item(page, "Filler PLC cell");
  const before = await left(filler);
  await drag(page, await middle(filler), 0, -60);
  await expect(status(page)).toHaveText("Unsaved changes");
  await filler.focus();
  await page.keyboard.press("ArrowLeft");
  await expect.poll(() => left(filler)).toBe(before - 100);
  await page.keyboard.press("Control+z");
  await expect.poll(() => left(filler)).toBe(before);
  await page.getByRole("button", { name: "Redo" }).click();
  await expect.poll(() => left(filler)).toBe(before - 100);

  await page.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByText("Version 2 is published.")).toBeVisible();
  await expect(status(page)).toHaveText("Published version 2");

  await page.getByRole("button", { name: "Restore version 1" }).click();
  await expect(status(page)).toHaveText("Draft saved as version 3");
  await expect.poll(() => left(filler)).toBe(before);
});

test("draw a conveyor and a zone, link machines, size by number, and the draft autosaves", async ({ page }) => {
  await open(page);
  const canvas = page.getByTestId("layout-canvas");
  const box = (await canvas.boundingBox())!;
  const low = { x: box.x + box.width * 0.2, y: box.y + box.height * 0.75 };

  await page.getByRole("button", { name: "Draw conveyor" }).click();
  await drag(page, low, 200, 0);
  await expect(item(page, "Conveyor 3")).toBeVisible();
  await page.getByRole("button", { name: "Draw zone" }).click();
  await drag(page, { x: low.x + 300, y: low.y }, 120, 60);
  await expect(item(page, "Zone 2")).toBeVisible();

  await page.getByRole("button", { name: "Link", exact: true }).click();
  const links = canvas.locator("[data-link]");
  const had = await links.count();
  await item(page, "Palletizing robot").click();
  await item(page, "Filler PLC cell").click();
  await expect(links).toHaveCount(had + 1);

  await page.getByRole("button", { name: "Select", exact: true }).click();
  await item(page, "Cap press").click();
  const width = page.getByLabel("Width", { exact: true });
  await width.fill("2600");
  await width.press("Enter");
  await expect(width).toHaveValue("2600");
  await page.getByRole("button", { name: "Turn 90°" }).click();
  await expect(page.getByLabel("Rotation (degrees)")).toHaveValue("90");

  await expect(status(page)).toHaveText(/Draft saved as version \d+/, { timeout: 15_000 });
  await page.reload();
  await expect(item(page, "Conveyor 3")).toBeVisible();
  await expect(status(page)).toHaveText(/Draft saved as version \d+/);
});

test("overlapping machines are listed and stop publishing until fixed", async ({ page }) => {
  await open(page);
  await item(page, "Cap press").click();
  const x = page.getByLabel("From left");
  await x.fill("2000");
  await x.press("Enter");
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByRole("button", { name: /overlap/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Publish" })).toBeDisabled();
  await page.getByRole("button", { name: "Undo" }).click();
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByRole("button", { name: /overlap/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Publish" })).toBeEnabled();
});

test("a click selects without moving, and a typed value stays with its own item", async ({ page }) => {
  await open(page);
  await page.getByLabel("Snap to grid").selectOption("1000");
  const press = item(page, "Cap press");
  const before = await left(press);
  await press.click();
  await expect(status(page)).toHaveText("Published version 1");
  await page.getByLabel("Name").fill("Capping press");
  await item(page, "Filler PLC cell").click();
  await expect(item(page, "Capping press")).toBeVisible();
  await expect(page.getByLabel("Name")).toHaveValue("Filler PLC cell");
  expect(await left(item(page, "Capping press"))).toBe(before);
});

test("delete and place a machine again", async ({ page }) => {
  await open(page);
  await item(page, "Cap press").focus();
  await page.keyboard.press("Delete");
  await expect(item(page, "Cap press")).toHaveCount(0);
  await page.getByRole("button", { name: "Place Cap press" }).click();
  await expect(item(page, "Cap press")).toBeVisible();
});

test("a phone shows the drawing without tools", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(URL);
  await expect(page.getByText("Editing needs a computer.")).toBeVisible();
  await expect(item(page, "Filler PLC cell")).toBeVisible();
  await expect(page.getByRole("toolbar")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Publish" })).toHaveCount(0);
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
  await expect(page.getByRole("button", { name: "Publish" })).toBeEnabled();
});
