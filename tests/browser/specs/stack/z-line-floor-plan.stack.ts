import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import { api, as, plantAndLines } from "./people";

/**
 * Brief 317 on the real stack: the SAMPLE DXF is uploaded on the Layout page, matched, edited, published and seen on the
 * line map with the plant's drawing behind it. Named z- so the added line does not change what other stack specs count.
 */
const PLAN = process.env.STACK_FLOOR_PLAN ?? "";
const MACHINES = ["Filler", "Capper", "Labeler", "Palletizer robot", "Case packer robot"];

test("upload the sample floor plan, match, edit, publish and see it on the map", async ({ browser }) => {
  const owner = await api("owner");
  const { plantId } = await plantAndLines(owner);
  const line = await owner.post(`/plants/${plantId}/lines`, { name: "Sample juice line (floor plan)" });
  expect(line.status, JSON.stringify(line.body)).toBeLessThan(300);
  const lineId = line.body.id;
  for (const name of MACHINES) expect((await owner.post(`/lines/${lineId}/machines`, { name })).status).toBeLessThan(300);

  const { context, page } = await as(browser, "owner");
  try {
    await page.goto(`/lines/${lineId}/layout-editor`);
    await page.getByRole("button", { name: "Import floor plan" }).click();
    await page.getByLabel("Floor plan (DXF)").setInputFiles(PLAN);
    await page.getByRole("button", { name: "Read drawing" }).click();
    await expect(page.getByRole("heading", { name: "What was read" })).toBeVisible();
    for (const name of MACHINES) await expect(page.getByLabel(`Machine for ${name}`).locator("option:checked")).toHaveText(name);
    await page.getByRole("button", { name: /Open in the editor with \d+ footprints/ }).click();

    const status = page.getByTestId("save-status");
    await expect(status).toHaveText("Draft saved as version 1");
    await expect(page.locator('[data-testid="layout-canvas"] [data-floor-plan]')).toHaveCount(1);
    await page.locator('[data-testid="layout-canvas"] [data-item="Filler"]').focus();
    await page.keyboard.press("ArrowLeft");
    await page.getByRole("button", { name: "Save draft" }).click();
    await expect(status).toHaveText("Draft saved as version 1");
    await page.getByRole("button", { name: "Publish" }).click();
    await page.getByRole("button", { name: "Publish now" }).click();
    await expect(status).toHaveText("Published version 1");

    await page.goto(`/lines/${lineId}/map`);
    const map = page.locator("[data-line-map]").filter({ visible: true });
    await expect(map.locator("[data-machine]")).toHaveCount(MACHINES.length);
    await expect(map.locator("[data-floor-plan]")).toHaveCount(1);
    await page.getByLabel("Show floor plan").filter({ visible: true }).uncheck();
    await expect(map.locator("[data-floor-plan]")).toHaveCount(0);
  } finally {
    await context.close();
  }
});

test("a large drawing is read in the background: leave, come back, finish the import", async ({ browser }) => {
  const owner = await api("owner");
  const { plantId } = await plantAndLines(owner);
  const line = await owner.post(`/plants/${plantId}/lines`, { name: "Sample juice line (large plan)" });
  expect(line.status, JSON.stringify(line.body)).toBeLessThan(300);
  const lineId = line.body.id;
  // The same SAMPLE drawing, made large with DXF comment records (group code 999), which the reader skips.
  const comment = `999\nSAMPLE padding ${"x".repeat(200)}\n`;
  const large = Buffer.concat([Buffer.from(comment.repeat(28_000)), readFileSync(PLAN)]);

  const { context, page } = await as(browser, "owner");
  try {
    await page.goto(`/lines/${lineId}/layout-editor`);
    await page.getByRole("button", { name: "Import floor plan" }).click();
    await page.getByLabel("Floor plan (DXF)").setInputFiles({ name: "sample_large.dxf", mimeType: "application/dxf", buffer: large });
    const accepted = page.waitForResponse((r) => r.url().includes("/layout-import/preview") && r.request().method() === "POST");
    await page.getByRole("button", { name: "Read drawing" }).click();
    expect((await accepted).status()).toBe(202);
    await page.goto(`/lines/${lineId}/map`);
    await page.goto(`/lines/${lineId}/layout-editor`);
    await expect(page.getByRole("heading", { name: "What was read" }).filter({ visible: true })).toBeVisible({ timeout: 30_000 });
    await page.getByRole("button", { name: /Open in the editor with \d+ footprints/ }).filter({ visible: true }).click();
    await expect(page.getByTestId("save-status").filter({ visible: true })).toHaveText("Draft saved as version 1");
    await expect(page.locator('[data-testid="layout-canvas"] [data-floor-plan]').filter({ visible: true })).toHaveCount(1);
  } finally {
    await context.close();
  }
});
