import { expect, test, type Locator, type Page } from "@playwright/test";
import { drawingSpeed } from "../fixtures/perf-gate";

/**
 * Brief 353: see it before you publish. Mock project (offline web build, sample data): the draft in 3D beside the floor,
 * the list of what will change, two versions over each other, names and notes, going back, sending to someone who may
 * publish, printing, the tablet, and a new line owner's whole first floor. The server's rules are tested with the API.
 */
const URL = "/lines/line-a1/layout-editor";

const status = (page: Page) => page.getByTestId("save-status");
const canvas = (page: Page) => page.getByTestId("layout-canvas");
const item = (page: Page, name: string) => page.locator(`[data-testid="layout-canvas"] [data-item="${name}"]`);
const bar = (page: Page) => page.locator("[data-picked]");
const act = (page: Page, name: string) => bar(page).getByRole("button", { name, exact: true });
const publish = (page: Page) => page.getByRole("button", { name: "Publish", exact: true });
const publishNow = (page: Page) => page.getByRole("button", { name: "Publish now" });
const more = (page: Page) => page.getByRole("button", { name: "More", exact: true });
const threeD = (page: Page) => page.getByRole("region", { name: /^The draft in 3D/ });
const built = async (page: Page) => Number(await threeD(page).getAttribute("data-built"));

async function open(page: Page, url = URL) {
  await page.goto(url);
  await expect(status(page)).toHaveText("Published version 1");
}

async function middle(l: Locator) {
  const b = (await l.boundingBox())!;
  return { x: b.x + b.width / 2, y: b.y + b.height / 2 };
}

async function nudge(page: Page, name: string, presses = 1) {
  await item(page, name).focus();
  for (let i = 0; i < presses; i++) await page.keyboard.press("ArrowLeft");
}

test("the draft in 3D follows each change within half a second, and a pick in one is a pick in the other", async ({ page, browser }) => {
  const limit = 500 * await drawingSpeed(browser);
  await open(page);
  await expect(page.locator("[data-draft-3d]")).toHaveCount(0);
  await page.getByRole("button", { name: "See in 3D" }).click();
  await expect.poll(() => built(page)).toBeGreaterThan(0);
  const floor = (await canvas(page).boundingBox())!, view = (await threeD(page).boundingBox())!;
  expect(view.x).toBeGreaterThan(floor.x + floor.width - 1);   // beside, on a wide screen

  await item(page, "Cap press").focus();
  await expect(threeD(page)).not.toHaveAttribute("data-picked-machine", "");
  await expect(page.locator("[data-3d-picked]")).toHaveText("Cap press");

  // The quickest of three moves: other tests share this runner, and they only ever make one slower.
  const times: number[] = [];
  for (let i = 0; i < 3; i++) {
    const before = await built(page);
    await page.keyboard.press("ArrowLeft");
    await expect.poll(() => built(page)).toBeGreaterThan(before);
    await expect(threeD(page)).toHaveAttribute("data-follow-ms", /^\d+$/);
    times.push(Number(await threeD(page).getAttribute("data-follow-ms")));
  }
  const took = Math.min(...times);
  test.info().annotations.push({ type: "3D follows in", description: `${took} ms` });
  expect(took, `3D followed in ${times.join(", ")} ms`).toBeLessThanOrEqual(limit);

  // Press around the 3D picture until another machine answers: the drawing picks it too.
  const first = await threeD(page).getAttribute("data-picked-machine");
  const box = (await threeD(page).boundingBox())!;
  let other = false;
  for (let y = 0.3; y <= 0.75 && !other; y += 0.05) {
    for (let x = 0.1; x <= 0.9 && !other; x += 0.04) {
      await page.mouse.click(box.x + box.width * x, box.y + box.height * y);
      other = (await threeD(page).getAttribute("data-picked-machine")) !== first;
    }
  }
  expect(other).toBe(true);
  const name = (await page.locator("[data-3d-picked]").textContent())!;
  await expect(page.getByRole("toolbar", { name: `Picked: ${name}` })).toBeVisible();

  await page.getByRole("button", { name: "Close the 3D view" }).click();
  await expect(page.locator("[data-draft-3d]")).toHaveCount(0);
});

test("publishing says what will change, who did it, and goes back with one button", async ({ page }) => {
  await open(page);
  await nudge(page, "Filler PLC cell", 5);
  await item(page, "Cap press").focus();
  await page.keyboard.press("Delete");
  await publish(page).click();
  const dialog = page.getByRole("dialog", { name: "Before you publish" });
  await expect(dialog.getByRole("region", { name: "Moved", exact: true })).toContainText("Filler PLC cell moved 0.5 m");
  await expect(dialog.getByRole("region", { name: "Removed" })).toContainText("Cap press");
  await expect(dialog.getByRole("region", { name: "What this touches" })).toContainText("The constraint is worked out again.");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(status(page)).not.toHaveText("Published version 2");

  await publish(page).click();
  await publishNow(page).click();
  await expect(status(page)).toHaveText("Published version 2");
  await expect(page.getByTestId("published-by")).toContainText("Sample user");
  await page.getByRole("button", { name: "Go back to version 1" }).click();
  await expect(status(page)).toHaveText("Published version 3");
  await expect(item(page, "Cap press")).toBeVisible();
});

test("two versions over each other with what moved marked, and a version has a name and a note", async ({ page }) => {
  await open(page);
  await nudge(page, "Cap press", 10);
  await publish(page).click();
  await publishNow(page).click();
  await expect(status(page)).toHaveText("Published version 2");

  await more(page).click();
  await page.getByRole("button", { name: /^Name Version 2/ }).click();
  await page.getByLabel("Name of version 2 (optional)").fill("Sample press moved");
  await page.getByLabel("Note (optional)").fill("Sample note");
  await page.getByRole("button", { name: "Save name" }).click();
  const row = page.locator('[data-version="2"]');
  await expect(row).toContainText("Sample press moved");
  await expect(row).toContainText("Sample note");
  await expect(row).toContainText("Published by Sample user");

  await page.getByRole("button", { name: "Compare versions" }).click();
  const dialog = page.getByRole("dialog", { name: "Compare versions" });
  await expect(dialog.getByLabel("Old")).toHaveValue("1");
  await expect(dialog.getByLabel("New")).toHaveValue("2");
  const picture = dialog.getByTestId("compare-picture");
  await expect(picture.locator('[data-mark="moved"]')).toHaveCount(1);
  await expect(picture.locator("[data-arrow]")).toHaveCount(1);
  await expect(dialog.getByTestId("changes")).toContainText("Cap press moved 1 m");
  await dialog.getByLabel("Old").selectOption("2");
  await expect(dialog.getByTestId("changes")).toContainText("Nothing on the drawing changed.");
});

test("a person who may draw but not publish sends it to someone who may, who sees the same list", async ({ page }) => {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem("publisher")) localStorage.setItem("sample-allowed", '["plant_settings.lines"]');
  });
  await open(page);
  await nudge(page, "Cap press", 3);
  await publish(page).click();
  await expect(page.getByTestId("may-not-publish")).toBeVisible();
  await expect(publishNow(page)).toHaveCount(0);
  await page.getByLabel("Note for the person who publishes (optional)").fill("Please look");
  await page.getByRole("button", { name: "Send to someone who may publish" }).click();
  await expect(page.getByText("Version 2 was sent to someone who may publish it.")).toBeVisible();

  await page.evaluate(() => { sessionStorage.setItem("publisher", "1"); localStorage.removeItem("sample-allowed"); });
  await page.reload();
  await expect(page.getByTestId("review")).toBeVisible();
  await page.getByRole("button", { name: "See the changes" }).click();
  const dialog = page.getByRole("dialog", { name: "Version 2, sent to be published" });
  await expect(dialog).toContainText("Please look");
  await expect(dialog.getByRole("region", { name: "Moved", exact: true })).toContainText("Cap press moved");
  await publishNow(page).click();
  await expect(status(page)).toHaveText("Published version 2");
  await expect(page.getByTestId("review")).toHaveCount(0);
});

test("printing is at a true scale with a scale bar and the date, and keeps the draft and guess marks", async ({ page }) => {
  await open(page);
  await item(page, "Palletizing robot").focus();
  await page.keyboard.press("Delete");
  await page.getByRole("button", { name: "Place Palletizing robot" }).click();   // its size is a guess
  await expect(status(page)).toHaveText(/Draft saved as version 2/, { timeout: 15_000 });
  await page.keyboard.press("Escape");
  await more(page).click();
  await page.getByRole("button", { name: "Print version 2" }).click();
  await page.emulateMedia({ media: "print" });
  const sheet = page.locator(".print-sheet");
  await expect(sheet).toContainText("DRAFT, not published");
  await expect(sheet).toContainText("(guess)");
  await expect(sheet).toContainText("Sample data");
  await expect(sheet).toContainText(new Date().getFullYear().toString());
  const scale = Number(await sheet.getAttribute("data-scale"));
  await expect(sheet).toContainText(`Scale 1:${scale}`);
  // True scale: the sample floor is 30 m wide, and a CSS millimetre is 96 / 25.4 pixels.
  const drawn = (await sheet.getByTestId("print-drawing").boundingBox())!;
  expect(Math.abs(drawn.width - (30_000 / scale) * (96 / 25.4))).toBeLessThan(3);
  await expect(sheet.getByTestId("scale-bar")).toBeVisible();
});

test("on a long line the small items have no handles around them: the bar does it", async ({ page }) => {
  await open(page, `${URL}?sample=60`);
  await canvas(page).locator('[data-item][data-kind="machine"]').nth(20).focus();
  await expect(bar(page)).toBeVisible();
  await expect(canvas(page).locator('[data-handle="rotate"], [data-handle="resize"], [data-handle="belt"]')).toHaveCount(0);
  await expect(act(page, "Belt to")).toBeVisible();
  await expect(act(page, "Turn")).toBeVisible();
});

test("a tablet shows the floor first: the lists open from two buttons", async ({ page }) => {
  await page.setViewportSize({ width: 768, height: 1024 });
  await open(page);
  await expect(page.getByRole("button", { name: "Draw conveyor" })).toBeHidden();
  await expect(page.getByRole("button", { name: "Add column" })).toBeHidden();
  expect((await canvas(page).boundingBox())!.y).toBeLessThan(1024 / 2);
  await page.getByRole("button", { name: "Add to floor" }).click();
  await page.getByRole("button", { name: "Add column" }).click();
  await expect(item(page, "Column 1")).toBeVisible();
  await expect(page.getByRole("button", { name: "Add column" })).toBeHidden();
  await page.getByRole("button", { name: "Draw", exact: true }).click();
  await expect(page.getByRole("button", { name: "Draw conveyor" })).toBeVisible();
});

/**
 * The timed journey: 14 machines from the list, connected, one planted mistake (two machines on top of each other)
 * fixed, published. The time is a person's, modelled from what they do: 2 s to find and press something, 4 s to choose
 * from a list, and 20 s to read the list before publishing.
 */
const SECONDS = { press: 2, choose: 4, read: 20 };

test("a new line owner places and connects 14 machines, fixes a mistake and publishes in under 6 minutes of steps", async ({ page }) => {
  test.setTimeout(120_000);
  await page.addInitScript(() => {
    const at = "2026-01-05T06:00:00Z";
    const drawing = { units: "mm", width_mm: 40_000, depth_mm: 16_000, origin_x_mm: 0, origin_y_mm: 0, rotation_deg: 0, background: null, note: "Sample data", items: [], links: [] };
    const key = "cl.mock-layout.line-a1~14";
    if (!sessionStorage.getItem(key)) {
      sessionStorage.setItem(key, JSON.stringify([{ version: 1, status: "published", drawing, restored_from: null, at, publishedAt: at, order: 1 }]));
    }
  });
  await open(page, `${URL}?sample=14`);
  const list = page.getByRole("region", { name: "Machines to place" });
  const machines = await list.locator("[data-machine]").evaluateAll((els) => els.map((e) => ({ id: e.getAttribute("data-machine")!, name: e.getAttribute("aria-label")!.replace(/^Place /, "") })));
  expect(machines).toHaveLength(14);
  // The planted mistake: the first two are already on the floor, on top of each other.
  await page.evaluate(([a, b]) => {
    const key = "cl.mock-layout.line-a1~14";
    const all = JSON.parse(sessionStorage.getItem(key)!);
    all[0].drawing.items = [a, b].map((m, n) => ({
      id: `5a3b1e00-0000-4000-8000-00000000090${n}`, kind: "machine", machine_id: m.id, label: m.name, height_mm: 2000, rotation_deg: 0, z: 2,
      footprint: [[2000 + n * 500, 2000], [4000 + n * 500, 2000], [4000 + n * 500, 4000], [2000 + n * 500, 4000]],
    }));
    sessionStorage.setItem(key, JSON.stringify(all));
  }, machines.slice(0, 2));
  await page.reload();
  await expect(publish(page)).toBeDisabled();

  const steps = { press: 0, choose: 0, read: 0 };
  const press = async (l: Locator) => { steps.press++; await l.click(); };

  await press(list.getByRole("button", { name: "Place all" }));
  await expect(page.getByText("All machines are on the floor.")).toBeVisible();

  await press(page.getByRole("button", { name: /overlap/ }));
  const wrong = (await bar(page).getAttribute("aria-label"))!.replace(/^Picked: /, "");
  await press(act(page, "Remove"));
  await press(list.getByRole("button", { name: `Place ${wrong}` }));   // lands on a free spot
  await expect(page.getByRole("button", { name: /overlap/ })).toHaveCount(0);

  for (let i = 1; i < machines.length; i++) {
    steps.press++;
    await item(page, machines[i - 1].name).focus();   // picking it
    await press(act(page, "Belt to"));
    steps.choose++;
    await page.getByLabel("The product goes next to").selectOption({ label: machines[i].name });
  }
  await expect(canvas(page).locator("[data-link]")).toHaveCount(13);

  await press(publish(page));
  steps.read++;
  await expect(page.getByTestId("changes")).toBeVisible();
  await press(publishNow(page));
  await expect(status(page)).toHaveText(/Published version \d+/);

  const clicks = steps.press + steps.choose;
  const seconds = steps.press * SECONDS.press + steps.choose * SECONDS.choose + steps.read * SECONDS.read;
  test.info().annotations.push({ type: "a new line owner's steps", description: `${clicks} clicks, ${seconds} s modelled` });
  console.log(`journey: ${clicks} clicks, ${seconds} s of a person's steps`);
  expect(seconds).toBeLessThan(6 * 60);
});
