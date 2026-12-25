import { expect, test, type Locator, type Page } from "@playwright/test";

/**
 * Brief 350: pick several, move them together, guides, line up, copy and paste, size from any side, lock, all of it by
 * keyboard and said to a screen reader. Mock project (offline web build, sample data).
 */
const URL = "/lines/line-a1/layout-editor";
const [FILLER, PRESS, ROBOT] = ["Filler PLC cell", "Cap press", "Palletizing robot"];

const canvas = (page: Page) => page.getByTestId("layout-canvas");
const item = (page: Page, name: string) => page.locator(`[data-testid="layout-canvas"] [data-item="${name}"]`);
const said = (page: Page) => page.getByTestId("announce");
const bar = (page: Page, name: string) => page.getByRole("toolbar", { name: `Picked: ${name}` });
const act = (page: Page, name: string) => page.locator("[data-picked]").getByRole("button", { name, exact: true });
const undo = (page: Page) => page.getByRole("button", { name: "Undo" });
const x = async (l: Locator) => Number(await l.getAttribute("data-x"));
const y = async (l: Locator) => Number(await l.getAttribute("data-y"));

async function open(page: Page, url = URL) {
  await page.goto(url);
  await expect(page.getByTestId("save-status")).toHaveText("Published version 1");
}

async function box(l: Locator) {
  return (await l.boundingBox())!;
}

async function middle(l: Locator) {
  const b = await box(l);
  return { x: b.x + b.width / 2, y: b.y + b.height / 2 };
}
const centreOf = (page: Page, name: string) => middle(item(page, name).locator("polygon").last());

/** Screen pixels for one metre of floor. */
const metre = async (page: Page) => {
  const [, , w, h] = (await canvas(page).getAttribute("viewBox"))!.split(" ").map(Number);
  const b = await box(canvas(page));
  return 1000 / Math.max(w / b.width, h / b.height);
};
/** Where an item's sides are on the floor, mm. */
async function sides(page: Page, name: string) {
  const points = (await item(page, name).locator("polygon").last().getAttribute("points"))!.split(" ").map((p) => p.split(",").map(Number));
  const xs = points.map((p) => p[0]), ys = points.map((p) => p[1]);
  return { left: Math.min(...xs), right: Math.max(...xs), top: Math.min(...ys), bottom: Math.max(...ys) };
}

async function click(page: Page, name: string, shift = false) {
  const at = await centreOf(page, name);
  if (shift) await page.keyboard.down("Shift");
  await page.mouse.click(at.x, at.y);
  if (shift) await page.keyboard.up("Shift");
}

async function dragBy(page: Page, from: { x: number; y: number }, dx: number, dy: number, release = true) {
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(from.x + dx, from.y + dy, { steps: 6 });
  if (release) await page.mouse.up();
}

/** A point of the floor, in metres from its top-left corner. */
async function floorAt(page: Page, mx: number, my: number) {
  const m = await metre(page), at = await centreOf(page, PRESS);
  return { x: at.x + (mx - (await x(item(page, PRESS))) / 1000 - 1) * m, y: at.y + (my - (await y(item(page, PRESS))) / 1000 - 1) * m };
}

test("Shift picks several; they move together as one undo step", async ({ page }) => {
  await open(page);
  await click(page, FILLER);
  await click(page, PRESS, true);
  await expect(bar(page, "2 items")).toBeVisible();
  await expect(said(page)).toHaveText(`Picked 2 items: ${FILLER}, ${PRESS}.`);
  const before = [await y(item(page, FILLER)), await y(item(page, PRESS)), await y(item(page, ROBOT))];
  await dragBy(page, await centreOf(page, PRESS), 0, -(await metre(page)) * 2);
  await expect.poll(() => y(item(page, FILLER))).toBeLessThan(before[0]);
  expect(before[0] - (await y(item(page, FILLER)))).toBe(before[1] - (await y(item(page, PRESS))));
  expect(await y(item(page, ROBOT))).toBe(before[2]);
  await expect(said(page)).toContainText("2 items moved");
  await undo(page).click();
  expect([await y(item(page, FILLER)), await y(item(page, PRESS))]).toEqual(before.slice(0, 2));
});

test("a box picks what it touches; Ctrl+A picks everything; nudge and remove are one step each", async ({ page }) => {
  await open(page);
  await click(page, PRESS);   // to know where the floor is
  await page.keyboard.press("Escape");
  await dragBy(page, await floorAt(page, 1.5, 3.5), (await metre(page)) * 7, (await metre(page)) * 2, false);
  await expect(canvas(page).locator("[data-pickbox]")).toBeVisible();
  await page.mouse.up();
  await expect(item(page, FILLER)).toHaveAttribute("aria-pressed", "true");
  await expect(item(page, PRESS)).toHaveAttribute("aria-pressed", "true");
  await expect(item(page, ROBOT)).toHaveAttribute("aria-pressed", "false");
  await expect(item(page, "Zone 1")).toHaveAttribute("aria-pressed", "false");

  await page.keyboard.press("Control+a");
  await expect(bar(page, "6 items")).toBeVisible();
  const before = await x(item(page, ROBOT));
  await page.keyboard.press("ArrowRight");
  await expect.poll(() => x(item(page, ROBOT))).toBeGreaterThan(before);
  await page.keyboard.press("Delete");
  await expect(canvas(page).locator("[data-item]")).toHaveCount(0);
  await expect(said(page)).toHaveText("6 items removed.");
  await undo(page).click();
  await expect(canvas(page).locator("[data-item]")).toHaveCount(6);
});

test("guides show while dragging, with the distance to a neighbour, and Alt turns them off", async ({ page }) => {
  await open(page);
  const m = await metre(page);
  await click(page, PRESS);
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowUp");
  // Down again, not quite level: the guide takes it to the neighbours' height.
  await dragBy(page, await centreOf(page, PRESS), 0, 0.12 * m, false);
  await expect(page.locator('[data-guide="y"]').first()).toBeAttached();
  await expect(page.locator('[data-gap="left"]')).toContainText("m");
  await page.mouse.up();
  await expect.poll(() => y(item(page, PRESS))).toBe(await y(item(page, FILLER)));
  await expect(said(page)).toContainText("lines up with");
  await expect(page.locator("[data-guide]")).toHaveCount(0);

  await page.keyboard.down("Alt");
  await dragBy(page, await centreOf(page, PRESS), m, -m, false);
  await expect(page.locator("[data-guide]")).toHaveCount(0);
  await page.mouse.up();
  await page.keyboard.up("Alt");
  await expect.poll(() => y(item(page, PRESS))).toBeLessThan(await y(item(page, FILLER)));
});

test("line up and space evenly", async ({ page }) => {
  await open(page);
  await click(page, PRESS);
  for (let n = 0; n < 5; n++) await page.keyboard.press("Shift+ArrowUp");
  await click(page, FILLER, true);
  await click(page, ROBOT, true);
  await act(page, "Line up").click();
  await act(page, "Top").click();
  await expect.poll(() => y(item(page, FILLER))).toBe(await y(item(page, PRESS)));
  expect(await y(item(page, ROBOT))).toBe(await y(item(page, PRESS)));

  await page.keyboard.press("Escape");
  await click(page, PRESS);
  await page.keyboard.press("Shift+ArrowRight");
  await click(page, FILLER, true);
  await click(page, ROBOT, true);
  await act(page, "Space evenly").click();
  const [a, b, c] = [await x(item(page, FILLER)), await x(item(page, PRESS)), await x(item(page, ROBOT))];
  expect(b - a).toBe(c - b);
});

test("copy, paste and duplicate; a machine says why it is not copied", async ({ page }) => {
  await open(page);
  await click(page, PRESS);
  await page.keyboard.press("Control+c");
  await expect(page.getByTestId("note")).toContainText("A machine is on the floor once");
  await page.keyboard.press("Control+d");
  await expect(page.getByTestId("note")).toContainText("A machine is on the floor once");
  await expect(canvas(page).locator('[data-kind="machine"]')).toHaveCount(3);

  const from = await floorAt(page, 3, 8);
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Draw wall" }).click();
  await dragBy(page, from, (await metre(page)) * 3, (await metre(page)) * 0.5);
  await expect(item(page, "Wall 1")).toBeVisible();
  await page.keyboard.press("Control+c");
  await page.keyboard.press("Control+v");
  await expect(item(page, "Wall 2")).toBeVisible();
  await page.getByRole("button", { name: "Paste" }).click();
  await expect(item(page, "Wall 3")).toBeVisible();
  await act(page, "Duplicate").click();
  await expect(item(page, "Wall 4")).toBeVisible();
});

test("sizing from a side holds the other side still and shows the size; also a turned item", async ({ page }) => {
  await open(page);
  await click(page, PRESS);
  const m = await metre(page), left = await x(item(page, PRESS));
  const handle = canvas(page).locator('[data-handle="resize"][data-side="-1,0"] rect');
  await dragBy(page, await middle(handle), -m, 0, false);
  await expect(canvas(page).locator("[data-size]")).toContainText("×");
  await page.mouse.up();
  await expect.poll(() => x(item(page, PRESS))).toBeLessThan(left);
  expect((await sides(page, PRESS)).right).toBe(9000);

  await act(page, "Turn").click();
  const before = await sides(page, PRESS);
  await dragBy(page, await middle(canvas(page).locator('[data-handle="resize"][data-side="-1,0"] rect')), 0, -m);   // its left side is now on top
  await expect.poll(async () => (await sides(page, PRESS)).top).toBeLessThan(before.top);
  const after = await sides(page, PRESS);
  expect([after.bottom, after.left, after.right]).toEqual([before.bottom, before.left, before.right]);
});

test("a locked item stays put until unlocked", async ({ page }) => {
  await open(page);
  await click(page, PRESS);
  await act(page, "Lock").click();
  const before = await x(item(page, PRESS));
  await expect(item(page, PRESS)).toHaveAttribute("data-locked", "true");
  await expect(canvas(page).locator("[data-handle]")).toHaveCount(0);
  await dragBy(page, await centreOf(page, PRESS), 80, 0);
  expect(await x(item(page, PRESS))).toBe(before);
  await click(page, PRESS);
  await page.keyboard.press("Delete");
  await expect(page.getByTestId("note")).toContainText("locked");
  await page.keyboard.press("Control+a");
  await expect(item(page, PRESS)).toHaveAttribute("aria-pressed", "false");
  await click(page, PRESS);
  await act(page, "Unlock").click();
  await dragBy(page, await centreOf(page, PRESS), 80, 0);
  await expect.poll(() => x(item(page, PRESS))).toBeGreaterThan(before);
});

test("all of it by keyboard: pick two, move them, line them up, and hear it", async ({ page }) => {
  await open(page);
  await item(page, FILLER).focus();
  await expect(said(page)).toHaveText(`Picked ${FILLER}.`);
  await page.keyboard.press("Shift+Space");
  await expect(said(page)).toContainText("Picking several");
  await item(page, PRESS).focus();
  await page.keyboard.press("Shift+Space");
  await expect(said(page)).toHaveText(`Picked 2 items: ${FILLER}, ${PRESS}.`);
  await page.keyboard.press("ArrowUp");
  await expect(said(page)).toContainText("2 items moved 0.1 m up.");
  await page.keyboard.press("r");
  await expect(said(page)).toContainText("2 items turned");
  await act(page, "Line up").press("Enter");
  await act(page, "Left").press("Enter");
  await expect.poll(() => x(item(page, FILLER))).toBe(await x(item(page, PRESS)));
  await page.keyboard.press("Escape");
  await expect(said(page)).toHaveText("Nothing picked.");
});

test("at 60 machines on a tablet the machines are told apart by their numbers", async ({ page }) => {
  await page.setViewportSize({ width: 768, height: 1024 });
  await open(page, `${URL}?sample=60`);
  const names = await canvas(page).locator("g[aria-hidden] text").allTextContents();
  expect(names.filter((n) => /^\d+$/.test(n)).length).toBeGreaterThanOrEqual(55);
});

test.describe("a tablet, with a finger", () => {
  test.use({ viewport: { width: 768, height: 1024 }, hasTouch: true });

  test("the side menu starts folded, the bar is one row under the drawing, and taps pick several", async ({ page }) => {
    await open(page);
    await expect(page.getByRole("button", { name: "Expand menu" })).toBeVisible();
    await page.getByRole("button", { name: "Pick several" }).tap();
    const tap = async (name: string) => { const at = await centreOf(page, name); await page.touchscreen.tap(at.x, at.y); };
    await tap(FILLER);
    await tap(PRESS);
    await expect(bar(page, "2 items")).toBeVisible();
    const row = await box(bar(page, "2 items")), floor = await box(canvas(page));
    expect(row.y).toBeGreaterThanOrEqual(floor.y + floor.height);
    expect(row.height).toBeLessThan(64);
    for (const b of await page.locator("[data-picked] button").all()) expect((await box(b)).height).toBeGreaterThanOrEqual(43.5);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768);

    // Opened by the person, it stays open.
    await page.getByRole("button", { name: "Expand menu" }).tap();
    await page.reload();
    await expect(page.getByRole("button", { name: "Collapse menu" })).toBeVisible();
  });
});
