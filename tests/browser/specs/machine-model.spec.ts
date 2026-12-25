import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 318: the machine page's "3D model" card and the line's model list, offline web build (sample data): upload,
 * converting, ready or failed with the reason, preview, turn, replace, remove (asks first).
 */
const card = "[data-model-card]";
const STEP = { name: "SAMPLE_capper.step", mimeType: "model/step", buffer: Buffer.from("ISO-10303-21;\nHEADER;\nENDSEC;\n") };

const choose = (page: Page, file: { name: string; mimeType: string; buffer: Buffer }) =>
  page.locator(`${card} input[type="file"]`).setInputFiles(file);

test("upload converts to ready; preview and turn; a bad replacement fails with the reason; remove asks first", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/machines/mach-filler");
  const model = page.locator(card);
  await expect(model).toHaveAttribute("data-state", "ready");
  await expect(model).toContainText("SAMPLE_filler.step");
  await expect(model.getByText("Sample data")).toBeVisible();

  await model.getByRole("button", { name: "Preview and turn" }).click();
  const preview = model.locator("[data-model-preview]");
  await expect(preview.locator("canvas")).toBeVisible();
  await expect(preview).toHaveAttribute("data-turn", "0");
  await model.getByRole("button", { name: "Turn right" }).click();
  await expect(preview).toHaveAttribute("data-turn", "90");
  await model.getByRole("button", { name: "Turn left" }).click();
  await model.getByRole("button", { name: "Turn left" }).click();
  await expect(preview).toHaveAttribute("data-turn", "270");
  // A model exported lying on its side is stood up, in quarter turns (brief 324).
  await expect(preview).toHaveAttribute("data-tip", "0,0");
  await model.getByRole("button", { name: "Tip forward" }).click();
  await expect(preview).toHaveAttribute("data-tip", "90,0");
  await expect(model).toContainText("3.5 m wide, 2.6 m deep, 3.0 m high");
  await model.getByRole("button", { name: "Tip sideways" }).click();
  await expect(preview).toHaveAttribute("data-tip", "90,90");

  await choose(page, STEP);
  await expect(model).toHaveAttribute("data-state", "converting");
  await expect(model).toContainText("The earlier model is shown until the new one is ready");
  await expect(model).toHaveAttribute("data-state", "ready");
  await expect(model).toContainText("SAMPLE_capper.step");

  await choose(page, { ...STEP, name: "SAMPLE_broken.step", buffer: Buffer.from("not a model") });
  await expect(model).toHaveAttribute("data-state", "failed");
  await expect(model).toContainText("could not be read as STEP or IGES");

  await model.getByRole("button", { name: "Remove model" }).click();
  const ask = page.getByRole("alertdialog", { name: "Remove this 3D model?" });
  await ask.getByRole("button", { name: "Cancel" }).click();
  await expect(model).toHaveAttribute("data-state", "failed");
  await model.getByRole("button", { name: "Remove model" }).click();
  await ask.getByRole("button", { name: "Remove model" }).click();
  await expect(model).toHaveAttribute("data-state", "none");
  await expect(model).toContainText("draws this machine as the shape below");
  expect(errors).toEqual([]);
});

test("a file of the wrong kind is refused before it is sent", async ({ page }) => {
  await page.goto("/machines/mach-filler");
  await expect(page.locator(card)).toHaveAttribute("data-state", "ready");
  await choose(page, { name: "SAMPLE.stl", mimeType: "model/stl", buffer: Buffer.from("solid x") });
  await expect(page.locator(card).getByRole("alert")).toContainText("STEP");
  await expect(page.locator(card)).toContainText("SAMPLE_filler.step");
});

test.describe("@ 390", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test("the line's list says which machines have a model and leads to the card", async ({ page }) => {
    await page.goto("/lines/line-a1/3d");
    const list = page.locator("[data-line-models]");
    await expect(list).toContainText(/1 of \d+ machines have their own 3D model/);
    await expect(list.locator('li[data-drawn="model"]')).toHaveCount(1);
    expect(await list.locator('li[data-drawn="box"]').count()).toBeGreaterThan(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    await list.locator('li[data-drawn="model"] a').click();
    await expect(page).toHaveURL(/\/machines\/mach-filler#model-3d$/);
    await expect(page.locator(card)).toBeInViewport();
  });
});
