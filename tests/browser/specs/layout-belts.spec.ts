import { expect, test, type Locator, type Page } from "@playwright/test";

/**
 * Brief 351: belts that stay attached. Mock project (offline web build, sample data): an old drawing is offered "attach",
 * a belt is pulled from a machine's edge, follows its machines, is reversed, sized and given the suggested buffer; a
 * machine dropped on it joins the line; and a pulled belt reaches the live map beside the machine holding the line back.
 */
const URL = "/lines/line-a1/layout-editor";

const canvas = (page: Page) => page.getByTestId("layout-canvas");
const item = (page: Page, name: string) => canvas(page).locator(`[data-item="${name}"]`);
const bar = (page: Page) => page.locator("[data-picked]");
const act = (page: Page, name: string) => bar(page).getByRole("button", { name, exact: true });
const status = (page: Page) => page.getByTestId("save-status");
const links = (page: Page) => canvas(page).locator("[data-link]");
const shape = (l: Locator) => l.locator("polygon").last().getAttribute("points");

async function middle(l: Locator) {
  const b = (await l.boundingBox())!;
  return { x: b.x + b.width / 2, y: b.y + b.height / 2 };
}
const centreOf = (page: Page, name: string) => middle(item(page, name).locator("polygon").last());

async function drag(page: Page, from: { x: number; y: number }, to: { x: number; y: number }) {
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(to.x, to.y, { steps: 8 });
  await page.mouse.up();
}

async function pick(page: Page, name: string) {
  const at = await centreOf(page, name);
  await page.mouse.click(at.x, at.y);
  await expect(page.getByRole("toolbar", { name: `Picked: ${name}` })).toBeVisible();
}

test("an old drawing is offered attach; the belt then follows its machines, reverses and takes the suggested buffer", async ({ page }) => {
  await page.goto(URL);
  await expect(status(page)).toHaveText("Published version 1");
  const offers = page.getByLabel("Belts", { exact: true });
  await expect(offers).toContainText("Conveyor 1 touches Filler PLC cell and Cap press");
  await expect(status(page)).toHaveText("Published version 1");   // nothing changed by offering
  await offers.getByRole("button", { name: "Attach all 2" }).click();
  await expect(offers).toHaveCount(0);

  const belt = item(page, "Conveyor 1");
  const before = await shape(belt);
  await pick(page, "Cap press");
  const press = await centreOf(page, "Cap press");
  await drag(page, press, { x: press.x, y: press.y + 90 });
  await expect.poll(() => shape(belt)).not.toBe(before);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect.poll(() => shape(belt)).toBe(before);

  await pick(page, "Conveyor 1");
  await expect(page.getByText(/^Length /)).toBeVisible();
  await expect(act(page, "Turn")).toHaveCount(0);
  const suggestion = page.getByTestId("buffer-suggestion");
  await expect(suggestion).toContainText("Suggestion, not saved");
  const buffer = page.getByLabel("Buffer in units, Filler PLC cell to Cap press");
  await expect(buffer).toHaveValue("");
  await suggestion.getByRole("button", { name: /Use \d+ as the buffer/ }).click();
  await expect(buffer).not.toHaveValue("");
  await act(page, "Reverse").click();
  await expect(page.getByLabel("Link kind, Cap press to Filler PLC cell")).toBeVisible();
});

test("pull a belt from a machine's edge, drag its corner, and drop a machine on a belt", async ({ page }) => {
  await page.goto(URL);
  await expect(status(page)).toHaveText("Published version 1");
  await page.getByRole("button", { name: "Attach all 2" }).click();

  // Back from the last machine to the first, for rework.
  await pick(page, "Palletizing robot");
  const had = await links(page).count();
  const dot = canvas(page).locator('[data-handle="belt"]').last();   // under the machine
  await drag(page, await middle(dot), await centreOf(page, "Filler PLC cell"));
  await expect(links(page)).toHaveCount(had + 1);
  // The machine it went to is picked, ready for the next belt.
  await expect(page.getByRole("toolbar", { name: "Picked: Filler PLC cell" })).toBeVisible();
  await page.keyboard.press("Escape");
  await item(page, "Conveyor 3").focus();
  const loop = item(page, "Conveyor 3");
  const routed = await shape(loop);
  const corner = canvas(page).locator('[data-handle="corner"]').last();
  const at = await middle(corner);
  await drag(page, at, { x: at.x, y: at.y + 60 });
  await expect.poll(() => shape(loop)).not.toBe(routed);
  await expect(act(page, "Straighten")).toBeVisible();

  // Take the middle machine out: the neighbours are offered to each other. Undo, then put it back on the belt.
  await page.keyboard.press("Escape");
  await pick(page, "Cap press");
  await act(page, "Remove").click();
  await expect(page.getByRole("button", { name: "Join Filler PLC cell to Palletizing robot" })).toBeVisible();
  await page.getByRole("button", { name: "Join Filler PLC cell to Palletizing robot" }).click();
  const joined = canvas(page).locator('[data-kind="conveyor"]');
  const count = await joined.count();
  const from = await middle(page.getByRole("button", { name: "Place Cap press" }));
  const a = await centreOf(page, "Filler PLC cell"), b = await centreOf(page, "Palletizing robot");
  await drag(page, from, { x: (a.x + b.x) / 2, y: a.y });
  await expect(item(page, "Cap press")).toHaveCount(1);
  await expect(joined).toHaveCount(count + 1);   // the belt split in two
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(item(page, "Cap press")).toHaveCount(0);
  await expect(joined).toHaveCount(count);   // one undo takes it all back
});

test("from pulling a belt to the constraint using it: the published belt is on the live map beside the machine holding the line back", async ({ page }) => {
  await page.goto(`${URL}?sample=3`);
  await expect(status(page)).toHaveText("Published version 1");
  await page.getByRole("button", { name: "Attach all 2" }).click();
  await canvas(page).locator('[data-item][data-kind="machine"]').last().focus();
  await act(page, "Belt to").click();
  const first = (await canvas(page).locator('[data-item][data-kind="machine"]').first().getAttribute("data-item"))!;
  await page.getByLabel("The product goes next to").selectOption({ label: first });
  await expect(links(page)).toHaveCount(3);
  await expect(status(page)).toHaveText(/Draft saved as version \d+/, { timeout: 15_000 });
  await page.getByRole("button", { name: "Publish", exact: true }).click();
  await page.getByRole("button", { name: "Publish now" }).click();
  await expect(status(page)).toHaveText(/Published version \d+/);

  await page.goto("/lines/line-a1/map?sample=3");
  const map = page.locator("[data-line-map]");
  await expect(map.locator('[data-kind="conveyor"]')).toHaveCount(3);
  await expect(map.locator('[data-link="product"]')).toHaveCount(3);
  await expect(map.getByText("Holding the line back", { exact: true })).toBeVisible();
});
