import { expect, test } from "@playwright/test";

/**
 * Brief 332, mock project (offline web build, sample data): a manual that is only pictures. The upload says how many
 * pages have text, each value is marked "Read from a scan" with a picture of the place, a hard-to-read one says so,
 * a person confirms it, adds a part and a fault code by hand from a page, and the page works at 390 px.
 */
const scan = { name: "sample-scan.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.7\n% sample only\n") };

test.describe("scanned manual", () => {
  test("upload, check the picture, confirm, then type a part and a fault code from a page", async ({ page }) => {
    await page.goto("/machines/mach-filler/manuals");
    await page.getByLabel("Manual PDF").setInputFiles(scan);
    await expect(page.getByText("0 of 4 pages have text. 4 pages are pictures (scans).")).toBeVisible();
    await expect(page.getByText("0 pages with text, 4 pictures (scans). All read.")).toBeVisible();

    // Brief 348: a page that looks like a table but gave no rows is named, never passed over.
    await expect(page.getByText("1 page looks like a table but gave no rows: page 3 (scanned too coarsely). Scan at 200 dpi or more, or add by hand.")).toBeVisible();
    await expect(page.getByText(/no parts (were )?found/i)).toHaveCount(0);
    const review = page.getByRole("region", { name: /^To review/ });
    await expect(review.getByText("Read from a scan · needs review · 96%").filter({ visible: true })).toBeVisible();
    await expect(review.getByText("Hard to read: compare with the picture").filter({ visible: true })).toBeVisible();
    await expect(review.getByRole("img", { name: "Picture of the place 1756-IB16 was read from" }).filter({ visible: true })).toBeVisible();
    await review.getByRole("row", { name: /1756-IB16/ }).getByRole("button", { name: "Confirm" }).click();
    await expect(page.getByRole("region", { name: /^Spare-parts list/ }).getByText("1756-IB16").filter({ visible: true }).first()).toBeVisible();

    await page.getByRole("button", { name: "Add by hand" }).click();
    const form = page.getByRole("dialog", { name: "Add by hand" });
    await form.getByLabel("Page (1 to 4)").fill("3");
    await expect(form.getByRole("img", { name: "Page 3 of the manual" })).toBeVisible();
    await expect(form.getByRole("button", { name: "Save" })).toBeDisabled();
    await form.getByLabel("Part number").fill("LS-4471");
    await form.getByLabel("Manufacturer").fill("Sick");
    await form.getByRole("button", { name: "Save" }).click();
    await expect(form.getByRole("status")).toHaveText("LS-4471 added to the spare-parts list, from page 3.");
    await form.getByRole("button", { name: "Fault code" }).click();
    await form.getByLabel("Fault code", { exact: true }).last().fill("E-200");
    await form.getByLabel("Meaning").fill("Sample fault typed from the page");
    await form.getByRole("button", { name: "Save" }).click();
    await expect(form.getByRole("status")).toHaveText("Fault code E-200 saved, from page 3.");
    await page.keyboard.press("Escape");
    await expect(form).toBeHidden();
    await expect(page.getByRole("button", { name: "Add by hand" })).toBeFocused();
    await expect(page.getByText("Added by hand").filter({ visible: true }).first()).toBeVisible();
  });

  test("at 390 px the scan rows and the form fit without side scroll", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/machines/mach-filler/manuals");
    await page.getByLabel("Manual PDF").setInputFiles(scan);
    await expect(page.getByText("Read from a scan · needs review · 96%").filter({ visible: true })).toBeVisible();
    await page.getByRole("button", { name: "Add by hand" }).click();
    await expect(page.getByRole("dialog", { name: "Add by hand" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  });
});
