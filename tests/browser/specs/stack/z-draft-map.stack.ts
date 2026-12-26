import { expect, test, type Locator, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { api, as, plantAndLines } from "./people";

/**
 * Brief 343 on the real stack: machines imported, no layout, to a published map with areas in 3D. Every press a person
 * makes is counted. SHOTS_343=1 also writes the pictures of the draft for 3, 14 and 60 machines to docs/screenshots/343.
 * Named z- so the added lines do not change what other stack specs count. All data is invented sample data.
 */
const LINE = ["Depalletizer", "Rinser", "Filler", "Capper", "Cap check", "Pasteurizer", "Labeller", "Date coder",
  "Label check", "Accumulation table", "Case packer", "Case sealer", "Palletizer", "Stretch wrapper"];
const SHOTS = process.env.SHOTS_343 === "1";
const DIR = path.resolve(__dirname, "../../../../docs/screenshots/343");

async function newLine(label: string, names: string[]): Promise<string> {
  const owner = await api("owner");
  const { plantId } = await plantAndLines(owner);
  const line = await owner.post(`/plants/${plantId}/lines`, { name: label });
  expect(line.status, JSON.stringify(line.body)).toBeLessThan(300);
  for (const name of names) expect((await owner.post(`/lines/${line.body.id}/machines`, { name })).status).toBeLessThan(300);
  return line.body.id;
}

async function shot(page: Page, name: string, target?: Locator) {
  if (!SHOTS) return;
  mkdirSync(DIR, { recursive: true });
  await page.mouse.move(0, 0);
  await (target ?? page).screenshot({ path: path.join(DIR, `${name}.png`) });
}

test("14 machines and no layout to a published map with areas in 3D, with the presses counted", async ({ browser }) => {
  // Imported in no useful order: the rule puts them back from what they are called.
  const lineId = await newLine("Sample juice line (no floor plan)", [...LINE].reverse());
  const { context, page } = await as(browser, "owner");
  let presses = 0;
  const press = async (l: Locator) => { presses++; await l.click(); };
  const visible = (l: Locator) => l.filter({ visible: true });
  const started = Date.now();
  try {
    await page.goto(`/lines/${lineId}/map`);                       // the one address the person is given
    await press(visible(page.getByRole("link", { name: "draft a map from the machine list" })));
    const order = page.getByRole("list", { name: "Machines in the order product flows" });
    await expect(order.locator("li")).toHaveCount(LINE.length);
    await expect(order.locator("li").first()).toContainText("Depalletizer");
    await expect(order.locator("li").first()).toContainText("not measured");
    await shot(page, "order-14");
    // the one correction a person makes here: the two coders stand side by side
    presses++;
    await visible(page.getByLabel("Where Label check stands")).selectOption("beside");
    await press(page.getByRole("button", { name: "Use this draft" }));

    const status = visible(page.getByTestId("save-status"));
    await expect(status).toHaveText("Draft saved as version 1");
    await expect(visible(page.locator("[data-draft-notice]"))).toContainText("Draft: not to scale");
    await shot(page, "draft-14", page.getByTestId("layout-canvas"));
    await press(page.getByRole("button", { name: "Publish" }));
    await press(page.getByRole("button", { name: "Publish now" }));   // the list of what changes (brief 353)
    await expect(status).toHaveText("Published version 1");

    const tabs = page.getByRole("navigation", { name: "Line sections" });
    await press(visible(tabs.getByRole("link", { name: "Equipment", exact: true })));
    await press(visible(page.getByRole("link", { name: "Line map", exact: true })));
    await expect(visible(page.locator("[data-line-map] [data-machine]"))).toHaveCount(LINE.length);
    await expect(visible(page.locator("[data-draft-notice]"))).toContainText("Draft: not to scale");
    await press(visible(page.getByRole("button", { name: "Edit areas" })));
    await press(visible(page.getByRole("button", { name: "Approve areas" })));
    await expect(visible(page.locator("[data-areas-status]"))).toContainText("Areas approved");
    await press(visible(page.getByRole("link", { name: "3D view", exact: true })));
    await expect(visible(page.locator("[data-line-3d]"))).toBeVisible();
    await expect(visible(page.locator("[data-areas-status]"))).toContainText("Areas approved");
    if (SHOTS) await expect(page.getByText("Loading the 3D view").filter({ visible: true })).toHaveCount(0, { timeout: 30_000 });
    await shot(page, "3d-14");
  } finally {
    await context.close();
  }
  const seconds = Math.round((Date.now() - started) / 100) / 10;
  console.log(`brief 343 journey: ${presses} presses, ${seconds} s of machine time`);
  test.info().annotations.push({ type: "journey", description: `${presses} presses, ${seconds} s` });
  expect(presses).toBeLessThanOrEqual(10);
});

test("3 and 60 machines draft too", async ({ browser }) => {
  const { context, page } = await as(browser, "owner");
  try {
    for (const count of [3, 60]) {
      const names = count === 3 ? ["Filler", "Capper", "Labeller"] : Array.from({ length: count }, (_, i) => `${LINE[i % LINE.length]} ${i + 1}`);
      const lineId = await newLine(`Sample line of ${count} (no floor plan)`, names);
      await page.goto(`/lines/${lineId}/draft-layout`);
      await page.getByRole("button", { name: "Use this draft" }).filter({ visible: true }).click();
      await expect(page.getByTestId("save-status").filter({ visible: true })).toHaveText("Draft saved as version 1");
      await expect(page.locator('[data-testid="layout-canvas"] [data-item]').filter({ visible: true }).first()).toBeVisible();
      await shot(page, `draft-${count}`, page.getByTestId("layout-canvas").filter({ visible: true }));
    }
  } finally {
    await context.close();
  }
});

test("a sketch lies under the draft at the scale of one known distance", async ({ browser }) => {
  const lineId = await newLine("Sample line (sketch)", ["Filler", "Capper"]);
  const { context, page } = await as(browser, "owner");
  try {
    await page.goto(`/lines/${lineId}/draft-layout`);
    await page.getByRole("button", { name: "Use this draft" }).click();
    await expect(page.getByTestId("save-status")).toHaveText("Draft saved as version 1");
    await page.getByRole("button", { name: "Import floor plan" }).click();
    // an invented sketch, drawn by the browser itself
    const png = await page.evaluate(() => {
      const c = document.createElement("canvas");
      c.width = 800; c.height = 400;
      const g = c.getContext("2d")!;
      g.fillStyle = "white"; g.fillRect(0, 0, 800, 400);
      g.strokeStyle = "black"; g.lineWidth = 4; g.strokeRect(40, 40, 720, 320);
      g.font = "24px sans-serif"; g.fillStyle = "black"; g.fillText("SAMPLE sketch", 60, 80);
      return c.toDataURL("image/png").split(",")[1];
    });
    await page.getByLabel("Photo or sketch (JPEG or PNG)").setInputFiles({ name: "sample_sketch.png", mimeType: "image/png", buffer: Buffer.from(png, "base64") });
    const picture = page.getByRole("img", { name: "The picture to trace" });
    const box = (await picture.boundingBox())!;
    await picture.click({ position: { x: box.width * 0.2, y: box.height / 2 } });
    await picture.click({ position: { x: box.width * 0.8, y: box.height / 2 } });
    await page.getByLabel("Distance between the two points (metres)").fill("18");
    await page.getByRole("button", { name: "Put it under the drawing" }).click();
    await expect(page.getByTestId("save-status")).toHaveText("Draft saved as version 2");
    await expect(page.locator('[data-testid="layout-canvas"] [data-floor-plan]')).toHaveCount(1);
    await expect(page.locator("[data-draft-notice]")).toContainText("Draft: not to scale");
    await shot(page, "sketch-under", page.getByTestId("layout-canvas"));
  } finally {
    await context.close();
  }
});
