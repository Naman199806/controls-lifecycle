import { expect, test, type Page } from "@playwright/test";
import { api, as, plantAndLines } from "./people";

/**
 * Brief 324 on the real stack: two people edit the same layout in two sessions. The later save is told who changed it
 * and when, and offers to keep mine as a new draft or load theirs. Named z- so the added line does not change what
 * other stack specs count.
 */
const status = (page: Page) => page.getByTestId("save-status");
const clash = (page: Page) => page.getByTestId("draft-clash");

async function nudgeAndSave(page: Page, key: string) {
  await page.locator('[data-testid="layout-canvas"] [data-item="Sample zone"]').focus();
  await page.keyboard.press(key);
  await page.getByRole("button", { name: "Save draft" }).click();
}

test("two sessions on one layout: the later save never silently wins", async ({ browser }) => {
  const owner = await api("owner");
  const { plantId } = await plantAndLines(owner);
  const line = await owner.post(`/plants/${plantId}/lines`, { name: "Sample line (two editors)" });
  expect(line.status, JSON.stringify(line.body)).toBeLessThan(300);
  const lineId = line.body.id;

  const a = await as(browser, "owner");
  const b = await as(browser, "owner");
  try {
    // Version 1, published: what both people open.
    const zone = { id: "5a3b1e00-0000-4000-8000-000000000001", kind: "zone", label: "Sample zone",
      footprint: [[1000, 1000], [4000, 1000], [4000, 4000], [1000, 4000]] };
    const first = await owner.put(`/lines/${lineId}/layout/draft`, { width_mm: 20000, depth_mm: 10000, items: [zone] });
    expect(first.status, JSON.stringify(first.body)).toBe(200);
    expect((await owner.post(`/lines/${lineId}/layout/versions/1/publish`, {})).status).toBe(200);
    for (const { page } of [a, b]) {
      await page.goto(`/lines/${lineId}/layout-editor`);
      await expect(status(page)).toHaveText("Published version 1");
    }

    await nudgeAndSave(a.page, "ArrowRight");
    await expect(status(a.page)).toHaveText("Draft saved as version 2");
    await nudgeAndSave(b.page, "ArrowDown");
    await expect(clash(b.page)).toContainText("saved version 2 of this layout on");
    await expect(status(b.page)).toHaveText("Not saved");
    await clash(b.page).getByRole("button", { name: "Keep mine as a new draft" }).click();
    await expect(status(b.page)).toHaveText("Draft saved as version 3");
    await expect(clash(b.page)).toHaveCount(0);

    await nudgeAndSave(a.page, "ArrowRight");
    await expect(clash(a.page)).toContainText("saved version 3");
    await clash(a.page).getByRole("button", { name: "Load theirs" }).click();
    await expect(status(a.page)).toHaveText("Draft saved as version 3");
    await expect(clash(a.page)).toHaveCount(0);

    // The same draft in both: the second save of it is told too.
    await nudgeAndSave(a.page, "ArrowRight");
    await expect(status(a.page)).toHaveText("Draft saved as version 3");
    await nudgeAndSave(b.page, "ArrowDown");
    await expect(clash(b.page)).toContainText("saved version 3");
  } finally {
    await a.context.close();
    await b.context.close();
  }
});
