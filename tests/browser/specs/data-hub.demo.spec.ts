import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 187: one Data hub. Mock project (sample mode: a synthetic import history is seeded relative to "now").
 * The file name ends in `demo.spec.ts` so the "mock" project picks it up.
 */

const rows = (page: Page) => page.getByTestId("hub-row").filter({ visible: true });
const row = (page: Page, key: string) => rows(page).and(page.locator(`[data-source="${key}"]`));

test.describe("Data hub", () => {
  test.beforeEach(({}, info) => { test.skip(info.project.name === "stack", "Sample history is for the mock build."); });

  test("one row per source with freshness colours and one action", async ({ page }) => {
    await page.goto("/add-data");
    await expect(rows(page).first()).toBeVisible();
    const keys = await rows(page).evaluateAll((els) => els.map((e) => e.getAttribute("data-source")));
    expect(keys).toEqual(["stops", "work_orders", "assets", "plc", "storeroom", "manuals", "connections", "watched"]);
    await expect(row(page, "stops")).toHaveAttribute("data-fresh", "green");
    await expect(row(page, "work_orders")).toHaveAttribute("data-fresh", "amber");
    await expect(row(page, "assets")).toHaveAttribute("data-fresh", "red");
    await expect(row(page, "stops")).toContainText("86");
    await expect(row(page, "stops").getByRole("link", { name: /^4 skipped/ })).toBeVisible();
    for (const r of await rows(page).all()) await expect(r.getByRole("link", { name: /^(Import|Re-import|Fix|Set up)/ })).toHaveCount(1);
    await expect(row(page, "assets").getByRole("link", { name: /^Re-import/ })).toHaveAttribute("href", "/import/assets");
  });

  test("a failed import says what is wrong and offers Fix", async ({ page }) => {
    await page.goto("/add-data");
    const s = row(page, "storeroom");
    await expect(s.getByTestId("hub-problem")).toContainText("Column 'Part' missing: map 'Catalog no' to it.");
    await expect(s.getByRole("link", { name: /^Fix/ })).toBeVisible();
    await expect(page.getByTestId("data-hub")).not.toContainText(/Traceback|TypeError|\bat \w+ \(/);
  });

  test("import history per source, and a past preview re-opens", async ({ page }) => {
    await page.goto("/add-data");
    await row(page, "stops").getByRole("link", { name: "Stop log", exact: true }).click();
    await expect(page).toHaveURL(/\/add-data\/source\/stops$/);
    await expect(page.getByRole("heading", { level: 1, name: /Stop log: import history/ })).toBeVisible();
    const h = page.getByTestId("history-row").filter({ visible: true });
    await expect(h).toHaveCount(1);
    await expect(h).toContainText("Priya");
    await expect(h).toContainText("stop-log-nov.xlsx");
    await expect(h).toContainText("Imported");
    await h.getByRole("button", { name: "Open preview" }).click();
    await expect(page.getByTestId("past-preview")).toContainText("Stop end → end");
    await expect(page.getByTestId("past-preview")).toContainText("Jam at infeed");
  });

  test("failed imports show in the history in plain words", async ({ page }) => {
    await page.goto("/add-data/source/storeroom");
    const failed = page.locator('[data-testid="history-row"][data-result="failed"]').filter({ visible: true });
    await expect(failed).toHaveCount(1);
    await expect(failed.getByTestId("history-message")).toContainText("Column 'Part' missing");
  });

  test("old URLs still work: /import goes to the hub, /upload and /import/assets still open", async ({ page }) => {
    await page.goto("/import");
    await expect(page).toHaveURL(/\/add-data$/);
    await expect(page.getByTestId("data-hub")).toBeVisible();
    await page.goto("/upload");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.goto("/import/assets");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  });

  test("an empty tenant shows every source as never imported", async ({ page }) => {
    await page.goto("/add-data?empty=1");
    await expect(rows(page).first()).toBeVisible();
    await expect(row(page, "stops")).toHaveAttribute("data-fresh", "none");
    await expect(row(page, "stops").getByRole("link", { name: /^Import/ })).toBeVisible();
    await page.goto("/add-data?empty=0");
  });
});
