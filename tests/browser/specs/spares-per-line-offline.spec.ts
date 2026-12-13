import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 198: spares for each line, ready before the stop. Mock project (offline web build, synthetic parts and stock).
 * Parts list per machine, line coverage with gaps, low stock with the reorder suggestion and CSV, reserve on a work
 * order, and the phone width. File name ends in "offline" so the mock project in playwright.config.ts picks it up.
 */

const rows = (page: Page, id: string) => page.getByTestId(id);

test.describe("spares per line @ 1440", () => {
  test("parts list: add by hand, mark critical, import a CSV, see where a part is used", async ({ page }) => {
    await page.goto("/spares?tab=parts");
    await expect(page.getByRole("heading", { name: "Parts lists" })).toBeVisible();
    await expect(page.getByRole("combobox", { name: "Machine" })).toHaveValue("m-capper");
    await expect(rows(page, "part-row")).toHaveCount(4);

    await page.getByRole("textbox", { name: "Catalog number" }).fill("NEW-77/A");
    await page.getByRole("textbox", { name: "Vendor" }).fill("Siemens");
    await page.getByRole("spinbutton", { name: "Qty", exact: true }).fill("2");
    await page.getByRole("checkbox", { name: "Critical", exact: true }).check();
    await page.getByRole("button", { name: "Add part" }).click();
    await expect(rows(page, "part-row")).toHaveCount(5);
    await expect(page.getByRole("checkbox", { name: "NEW-77/A critical" })).toBeChecked();

    await page.getByRole("checkbox", { name: "1756-IB16/A critical" }).click();
    await expect(page.getByRole("checkbox", { name: "1756-IB16/A critical" })).toBeChecked();

    // CSV: one good row, one without a catalog number (skipped, and said so)
    await page.getByLabel("Parts list CSV").setInputFiles({
      name: "capper.csv", mimeType: "text/csv", buffer: Buffer.from("part_number,vendor,qty,critical\nFUSE-5A,Bussmann,10,no\n,Bussmann,1,no\n"),
    });
    await expect(page.locator("p[role=status]")).toContainText("Imported 1 part");
    await expect(page.locator("p[role=status]")).toContainText("row 3");
    await expect(rows(page, "part-row")).toHaveCount(6);

    // where used: BRG-6204 is on the capper and on the labeler
    await rows(page, "part-row").filter({ hasText: "BRG-6204" }).getByRole("button", { name: "Where used" }).click();
    const used = rows(page, "where-used");
    await expect(used).toContainText("Capping line · Capper 1 · 4 installed");
    await expect(used).toContainText("Capping line · Labeler 1 · 2 installed");

    await page.getByRole("button", { name: "Remove FUSE-5A" }).click();
    await expect(rows(page, "part-row")).toHaveCount(5);
  });

  test("line coverage: 2 of 4, the riskiest gap first with its source, and a count closes the gap", async ({ page }) => {
    await page.goto("/spares?tab=coverage");
    await expect(rows(page, "coverage-headline")).toHaveText("Critical spares covered: 2 of 4");
    const gaps = rows(page, "gap");
    await expect(gaps).toHaveCount(2);
    await expect(gaps.first()).toContainText("PN-OLD");
    await expect(gaps.first()).toContainText("A machine");
    await expect(gaps.first()).toContainText("(source: https://vendor.example/lifecycle/PN-OLD)");
    await expect(gaps.nth(1)).toContainText("BRG-6204");
    await expect(gaps.nth(1)).toContainText("2 available, 4 needed (source: storeroom stock)");

    await page.getByRole("link", { name: "Stock", exact: true }).click();
    await page.getByRole("textbox", { name: "Catalog number" }).fill("PN-OLD");
    await page.getByRole("spinbutton", { name: "On hand", exact: true }).fill("3");
    await page.getByRole("button", { name: "Save part" }).click();
    await expect(page.getByRole("spinbutton", { name: "PN-OLD on hand" })).toHaveValue("3");
    await page.getByRole("link", { name: "Line coverage" }).click();
    await expect(rows(page, "coverage-headline")).toHaveText("Critical spares covered: 3 of 4");
  });

  test("stock: a manual count and a CSV import; a bad row is reported, the rest land", async ({ page }) => {
    await page.goto("/spares?tab=stock");
    await expect(rows(page, "stock-row")).toHaveCount(4);
    const count = page.getByRole("spinbutton", { name: "SEN-42 on hand" });
    await count.fill("9");
    await count.blur();
    await expect(page.getByRole("spinbutton", { name: "SEN-42 on hand" })).toHaveValue("9");

    await page.getByLabel("Stock CSV").setInputFiles({
      name: "storeroom.csv", mimeType: "text/csv",
      buffer: Buffer.from("Part Number,On Hand,Min,Max,Bin\nFUSE-5A,20,5,30,D-01\nBAD-1,-2,0,0,Z\n"),
    });
    await expect(page.locator("p[role=status]")).toContainText("Imported 1 row");
    await expect(page.locator("p[role=status]")).toContainText("row 3");
    await expect(rows(page, "stock-row")).toHaveCount(5);
  });

  test("low stock lists what is below minimum with the quantity to reach max, and exports a CSV", async ({ page }) => {
    await page.goto("/spares?tab=low");
    const low = rows(page, "low-row");
    await expect(low).toHaveCount(2);
    await expect(low.filter({ hasText: "BRG-6204" })).toContainText("Order 8");   // 2 available, max 10
    await expect(low.filter({ hasText: "1756-IB16/A" })).toContainText("Order 2"); // 0 available, max 2
    await expect(page.getByText("Nothing is ordered or paid from here")).toBeVisible();

    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download CSV for purchasing" }).click();
    const file = await download;
    expect(file.suggestedFilename()).toBe("low-stock-akron-assembly.csv");
    const body = await (await import("node:fs/promises")).readFile((await file.path())!, "utf8");
    expect(body).toContain("catalog_number,vendor,description,bin,on_hand,reserved,min,max,reorder_qty");
    expect(body).toContain("BRG-6204,SKF,Deep groove bearing,B-12,2,0,4,10,8");
  });

  test("reserve on a work order: cannot over-reserve; closing the order uses the parts up once", async ({ page }) => {
    await page.goto("/spares?tab=reserved&order=WO-1048");
    await page.getByRole("combobox", { name: "Part", exact: true }).selectOption({ label: "BRG-6204 · 2 available · B-12" });
    await page.getByRole("spinbutton", { name: "Quantity" }).fill("5");
    await page.getByRole("button", { name: "Reserve", exact: true }).click();
    await expect(page.locator("p[role=alert]")).toContainText("only 2 available (2 on hand, 0 reserved)");

    await page.getByRole("spinbutton", { name: "Quantity" }).fill("2");
    await page.getByRole("button", { name: "Reserve", exact: true }).click();
    await expect(page.locator("p[role=status]")).toContainText("Reserved 2 of BRG-6204 for WO-1048");
    await expect(rows(page, "reservation")).toHaveCount(1);

    // nothing left to reserve for another order
    await page.getByRole("textbox", { name: "Work order" }).fill("WO-2000");
    await page.getByRole("spinbutton", { name: "Quantity" }).fill("1");
    await page.getByRole("button", { name: "Reserve", exact: true }).click();
    await expect(page.locator("p[role=alert]")).toContainText("only 0 available");

    // reserved parts show in stock, and the count has not moved yet
    await page.getByRole("link", { name: "Stock", exact: true }).click();
    await expect(rows(page, "stock-row").filter({ hasText: "BRG-6204" })).toContainText("2 reserved");
    await expect(page.getByRole("spinbutton", { name: "BRG-6204 on hand" })).toHaveValue("2");

    await page.goto("/spares?tab=reserved&order=WO-1048");
    await page.getByRole("button", { name: "Close order and use up parts" }).click();
    await expect(page.locator("p[role=status]")).toContainText("Order WO-1048 closed: 1 part used up.");
    await expect(rows(page, "reservation")).toHaveCount(0);
    await page.getByRole("button", { name: "Close order and use up parts" }).isDisabled();

    await page.getByRole("link", { name: "Stock", exact: true }).click();
    await expect(page.getByRole("spinbutton", { name: "BRG-6204 on hand" })).toHaveValue("0");
    await expect(rows(page, "stock-row").filter({ hasText: "BRG-6204" })).not.toContainText("reserved");
  });

  test("release gives a reservation back without changing the count", async ({ page }) => {
    await page.goto("/spares?tab=reserved&order=WO-77");
    await page.getByRole("combobox", { name: "Part", exact: true }).selectOption({ label: "SEN-42 · 6 available · C-03" });
    await page.getByRole("spinbutton", { name: "Quantity" }).fill("3");
    await page.getByRole("button", { name: "Reserve", exact: true }).click();
    await expect(rows(page, "reservation")).toHaveCount(1);
    await page.getByRole("button", { name: "Release" }).click();
    await expect(rows(page, "reservation")).toHaveCount(0);
    await page.getByRole("link", { name: "Stock", exact: true }).click();
    await expect(page.getByRole("spinbutton", { name: "SEN-42 on hand" })).toHaveValue("6");
  });

  test("the buy list is still the default tab", async ({ page }) => {
    await page.goto("/spares");
    await expect(page.getByRole("link", { name: "Buy list" })).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("heading", { level: 1, name: "Spares to buy" })).toBeVisible();
  });
});

test.describe("spares per line @ phone 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  const fits = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);

  test("coverage, parts, low stock and reserve fit the screen and stay usable", async ({ page }) => {
    await page.goto("/spares?tab=coverage");
    await expect(rows(page, "coverage-headline")).toHaveText("Critical spares covered: 2 of 4");
    await expect(rows(page, "gap").first()).toBeVisible();
    expect(await fits(page)).toBe(true);

    await page.goto("/spares?tab=parts");
    await expect(rows(page, "part-row")).toHaveCount(4);
    expect(await fits(page)).toBe(true);
    await expect(page.getByRole("button", { name: "Add part" })).toBeVisible();

    await page.goto("/spares?tab=low");
    await expect(rows(page, "low-row")).toHaveCount(2);
    expect(await fits(page)).toBe(true);

    await page.goto("/spares?tab=reserved&order=WO-5");
    await page.getByRole("combobox", { name: "Part", exact: true }).selectOption({ label: "SEN-42 · 6 available · C-03" });
    await page.getByRole("spinbutton", { name: "Quantity" }).fill("1");
    await page.getByRole("button", { name: "Reserve", exact: true }).click();
    await expect(rows(page, "reservation")).toHaveCount(1);
    expect(await fits(page)).toBe(true);
    const box = await page.getByRole("button", { name: "Release" }).boundingBox();
    expect(box!.height).toBeGreaterThanOrEqual(30);
  });
});
