import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 213: the plant's loss tree and fault-code map, in mock mode (offline demo, state held in the tab).
 * Start from the labelled sample tree, rename a reason (the id stays), map the biggest unmapped fault first, check a fault map CSV
 * (a bad row is explained), set the tree live, then change it: the request shows the before/after numbers of re-counting the last
 * 90 days and publishes only when Production and Quality have both approved. 390px has no sideways scroll.
 * The real rules (roll-up, validation, approvals, RLS) run in packages/store and tests/e2e/test_loss_tree.py on Postgres.
 * The demo state lives in the tab, so each test stays on client-side links after the first load.
 */
const tab = (page: Page, name: string | RegExp) => page.getByRole("navigation", { name: "Loss tree sections" }).getByRole("link", { name });
const row = (page: Page, name: string) => page.locator(`[data-testid="reason-row"][data-name="${name}"]`);

test.describe("loss tree", () => {
  test("start from the sample, rename, save, then map the biggest unmapped fault", async ({ page }) => {
    await page.goto("/settings/loss-tree");
    await expect(page.getByRole("heading", { level: 1, name: "Loss tree and fault map" })).toBeVisible();
    await expect(page.getByText("No loss tree yet")).toBeVisible();
    await page.getByRole("button", { name: "Start from the sample tree" }).click();
    await expect(page.getByTestId("sample-note")).toContainText("sample tree");
    await expect(row(page, "Jam at infeed")).toHaveAttribute("data-leaf", "1");
    // rename keeps the reason (same row, new name); the save bar appears and saves
    const input = page.getByLabel("Name of Jam at infeed");
    await input.fill("Infeed jam");
    await input.blur();
    await expect(page.getByTestId("save-bar")).toBeVisible();
    await page.getByRole("button", { name: "Save the tree" }).click();
    await expect(page.getByRole("status")).toContainText("Saved.");
    await expect(row(page, "Infeed jam")).toBeVisible();
    await expect(page.getByTestId("sample-note")).toHaveCount(0);
    // fault map: biggest minutes first
    await tab(page, "Fault map").click();
    const first = page.getByTestId("unmapped-row").first();
    await expect(first).toHaveAttribute("data-code", "F30");
    await expect(first).toContainText("90 min");
    await first.getByLabel("Reason for F30").selectOption({ label: "Breakdown › Filler › Valve or seal failure" });
    await first.getByRole("button", { name: "Map" }).click();
    await expect(page.getByRole("status")).toContainText("Map F30: saved.");
    await expect(page.getByTestId("map-row").filter({ hasText: "F30" })).toContainText("Valve or seal failure");
    await expect(page.getByTestId("unmapped-row").first()).toHaveAttribute("data-code", "F21");
  });

  test("import a fault map CSV: lines that fit are saved, a bad row is explained", async ({ page }) => {
    await page.goto("/settings/loss-tree");
    await page.getByRole("button", { name: "Start from the sample tree" }).click();
    await tab(page, "Fault map").click();
    await page.getByLabel("Fault map CSV").fill("code,reason,machine\nF21,Minor stop > Infeed > Jam at infeed,Filler 2\nF99,Not a reason,Filler 2\n");
    await page.getByRole("button", { name: "Check the file" }).click();
    const res = page.getByTestId("map-csv-result");
    await expect(res).toContainText("1 line can be saved, 1 cannot");
    await expect(res.getByRole("list", { name: "Rows that cannot be saved" })).toContainText("Row 3 (F99)");
    await res.getByRole("button", { name: "Save 1 line" }).click();
    await expect(page.getByTestId("map-row").filter({ hasText: "F21" })).toBeVisible();
    await expect(page.getByTestId("unmapped-row").filter({ hasText: "F21" })).toHaveCount(0);
  });

  test("after go-live a change shows before and after, and publishes only when Production and Quality approve", async ({ page }) => {
    await page.goto("/settings/loss-tree");
    await page.getByRole("button", { name: "Start from the sample tree" }).click();
    await tab(page, "Fault map").click();
    await page.getByLabel("Fault map CSV").fill("code,reason,machine\nF21,Minor stop > Infeed > Jam at infeed,Filler 2\n");
    await page.getByRole("button", { name: "Check the file" }).click();
    await page.getByTestId("map-csv-result").getByRole("button", { name: "Save 1 line" }).click();
    await tab(page, "Loss tree").click();
    await page.getByRole("button", { name: "Set the tree live" }).click();
    await expect(page.getByRole("status")).toContainText("live");
    // retire the jam reason into Format change: its 50 minutes move from minor stops to setup and changeover
    await page.getByLabel("Retire Jam at infeed into").selectOption({ label: "Setup › Changeover › Format change" });
    await page.getByRole("button", { name: "Show before and after" }).click();
    const pv = page.getByTestId("reroll-preview");
    await expect(pv).toContainText("2 of 5 stops move");
    await expect(pv.locator('[data-loss="minor_stops"]')).toContainText("50");
    await expect(pv.locator('[data-loss="setup_changeover"]')).toContainText("+50");
    await expect(page.getByRole("button", { name: "Send for approval" })).toBeDisabled();
    await page.getByLabel("Change title").fill("Fold jams into changeover");
    await page.getByLabel("Reason for the change").fill("Jams at the infeed are caused by format changes");
    await page.getByRole("button", { name: "Send for approval" }).click();
    await tab(page, /^Changes/).click();
    const ch = page.getByTestId("loss-change");
    await expect(ch).toHaveAttribute("data-status", "in_review");
    await ch.getByRole("button", { name: "Approve for Production" }).click();
    await expect(ch).toHaveAttribute("data-status", "in_review");
    await expect(ch.locator('[data-team="Quality"]')).toContainText("Waiting");
    await ch.getByRole("button", { name: "Approve for Quality" }).click();
    await expect(ch).toHaveAttribute("data-status", "published");
    await tab(page, "Loss tree").click();
    await expect(row(page, "Jam at infeed")).toContainText("Retired");
    await expect(row(page, "Jam at infeed")).toContainText("Format change");
  });

  test("phone: no sideways scroll", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/settings/loss-tree");
    await page.getByRole("button", { name: "Start from the sample tree" }).click();
    await expect(page.getByTestId("tree-editor")).toBeVisible();
    const wide = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1);
    expect(wide).toBe(false);
  });
});
