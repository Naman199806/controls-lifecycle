import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 197: a complete record for every machine, mock project (offline web build, sample data). The Record tab shows
 * a score ("Cap press: 0 of 9") and a "What's missing" list whose items go to the field; a nameplate photo only
 * SUGGESTS text (nothing is saved until Save); fault codes import from CSV; a record copies from an identical
 * machine (never the serial number); every edit is logged with who; the line view lists class A machines first;
 * and the page works at 390 px with no side scroll.
 * The mock keeps records in memory, so each test does its edits without a full page reload.
 */
const PRESS = "/machines/mach-press/record";
const NP = (page: Page) => page.getByRole("region", { name: "Nameplate" });
const score = (page: Page) => page.getByTestId("record-score");
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==", "base64");

test.describe("machine record @ 1440", () => {
  test("a machine has a Record tab; the score and what's missing start empty", async ({ page }) => {
    await page.goto("/machines/mach-press");
    await page.getByRole("navigation", { name: "Machine sections" }).filter({ visible: true }).getByRole("link", { name: "Record" }).click();
    await expect(page).toHaveURL(/\/machines\/mach-press\/record$/);
    await expect(score(page)).toHaveText("Cap press: 0 of 9");
    const missing = page.getByRole("region", { name: "What's missing" });
    await expect(missing.getByRole("link")).toHaveCount(9);
  });

  test("edit the nameplate: score rises, the change is logged with who, and a missing item goes to its field", async ({ page }) => {
    await page.goto(PRESS);
    await page.getByLabel("Your name").fill("Erin Walsh");
    await page.getByRole("link", { name: "Fill in: Serial number" }).click();
    await expect(NP(page).getByLabel("Vendor", { exact: true })).toBeFocused();
    await NP(page).getByLabel("Vendor", { exact: true }).fill("Schuler");
    await NP(page).getByLabel("Model", { exact: true }).fill("MC-40");
    await NP(page).getByLabel("Catalog number", { exact: true }).fill("MC-40-2200");
    await NP(page).getByLabel("Year built").fill("1850");
    await expect(NP(page).getByRole("alert")).toContainText("four-digit year");
    await expect(page.getByRole("button", { name: "Save nameplate" })).toBeDisabled();
    await NP(page).getByLabel("Year built").fill("2014");
    await page.getByRole("button", { name: "Save nameplate" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Nameplate saved." })).toBeVisible();
    await expect(score(page)).toHaveText("Cap press: 1 of 9");
    await expect(page.getByRole("list", { name: "Record changes" })).toContainText("Erin Walsh changed vendor");
    await expect(page.getByRole("link", { name: "Fill in: Vendor, model and catalog number" })).toHaveCount(0);
  });

  test("saving an unchanged nameplate says there is nothing to save", async ({ page }) => {
    await page.goto(PRESS);
    await page.getByRole("button", { name: "Save nameplate" }).click();
    await expect(NP(page).getByRole("status")).toContainText("Nothing to save");
    await expect(score(page)).toHaveText("Cap press: 0 of 9");
  });

  test("a nameplate photo only suggests: nothing is saved until Save, and typed values are not overwritten", async ({ page }) => {
    await page.goto(PRESS);
    await NP(page).getByLabel("Vendor", { exact: true }).fill("Typed vendor");
    await page.getByLabel("Nameplate photo").setInputFiles({ name: "plate.png", mimeType: "image/png", buffer: PNG });
    const suggestion = page.getByRole("region", { name: "Suggested from the photo" });
    await expect(suggestion).toContainText("Rockwell Automation");
    await suggestion.getByRole("button", { name: "Fill the empty fields" }).click();
    await expect(NP(page).getByLabel("Vendor", { exact: true })).toHaveValue("Typed vendor");
    await expect(NP(page).getByLabel("Serial number", { exact: true })).toHaveValue("C0A1B2C3");
    await expect(score(page)).toHaveText("Cap press: 0 of 9");           // still nothing saved
    await expect(page.getByRole("list", { name: "Record changes" })).toHaveCount(0);
  });

  test("documents, a CSV import of fault codes, contacts: the score reaches the right count", async ({ page }) => {
    await page.goto(PRESS);
    await page.getByLabel("Document kind").selectOption("plc_backup");
    await page.getByLabel("Document title").fill("PLC backup Dec 2026");
    await page.getByLabel("Document link or location").fill("\\\\plant-srv\\backups\\cap-press");
    await page.getByRole("button", { name: "Add document" }).click();
    await expect(page.getByRole("list", { name: "Documents" })).toContainText("PLC program backup");
    await expect(score(page)).toHaveText("Cap press: 1 of 9");

    const csv = 'code,meaning,usual fix,source\nF-12,"Torque high, press",Check the die,Manual p.40\nF-13,Position error,,\n,missing code,,\n';
    await page.getByLabel("Fault codes CSV").setInputFiles({ name: "codes.csv", mimeType: "text/csv", buffer: Buffer.from(csv) });
    const preview = page.getByRole("region", { name: "CSV preview" });
    await expect(preview).toContainText("2 fault codes ready to import");
    await expect(preview).toContainText("Row 4: needs a code and a meaning.");
    await preview.getByRole("button", { name: "Import 2" }).click();
    const table = page.getByRole("table", { name: "Fault codes" });
    await expect(table).toContainText("Torque high, press");
    await expect(table).toContainText("Manual p.40");
    await expect(score(page)).toHaveText("Cap press: 2 of 9");

    await page.getByRole("button", { name: "Add contact" }).click();
    await page.getByLabel("Contact 1 name").fill("Schuler service");
    await page.getByRole("button", { name: "Add contact" }).click();
    await page.getByLabel("Contact 2 name").fill("Erin Walsh");
    await page.getByRole("button", { name: "Save contacts" }).click();
    await expect(score(page)).toHaveText("Cap press: 3 of 9");
    await expect(page.getByLabel("Contact 2 role")).toHaveValue("internal_owner");
  });

  test("copy from an identical machine brings the record but never the serial number", async ({ page }) => {
    await page.goto(PRESS);
    await NP(page).getByLabel("Serial number", { exact: true }).fill("SN-PRESS-1");
    await page.getByRole("button", { name: "Save nameplate" }).click();
    await expect(score(page)).toHaveText("Cap press: 1 of 9");
    await page.getByLabel("Copy the record from").selectOption({ label: "Filler PLC cell" });
    await page.getByRole("button", { name: "Copy record" }).click();
    await expect(page.getByRole("status").filter({ hasText: "serial number and year" })).toBeVisible();
    await expect(NP(page).getByLabel("Vendor", { exact: true })).toHaveValue("Krones");
    await expect(NP(page).getByLabel("Serial number", { exact: true })).toHaveValue("SN-PRESS-1");
    await expect(page.getByRole("table", { name: "Fault codes" })).toContainText("F-231");
    await expect(page.getByRole("list", { name: "Documents" })).toContainText("Operator manual");
  });

  test("the line view lists critical machines first with what each is missing", async ({ page }) => {
    await page.goto(PRESS);
    const line = page.getByRole("region", { name: "Line record completeness" });
    const rows = line.getByRole("table", { name: "Records by machine" }).getByRole("row");
    await expect(rows.nth(1)).toContainText("Filler PLC cell");
    await expect(rows.nth(1)).toContainText("A");
    await expect(rows.nth(2)).toContainText("Palletizing robot");
    await expect(rows.nth(3)).toContainText("Cap press");
    await expect(line.getByRole("heading", { level: 2 })).toContainText(/^Filler line 1: \d+ of 27/);
    await rows.nth(2).getByRole("link", { name: "Serial number" }).click();
    await expect(page).toHaveURL(/\/machines\/mach-robot\/record#record-nameplate$/);
  });
});

test.describe("machine record @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });
  test("works on a phone: no side scroll, the missing list and the photo field are reachable", async ({ page }) => {
    await page.goto(PRESS);
    await expect(score(page)).toHaveText("Cap press: 0 of 9");
    const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);
    expect(await fits()).toBe(true);
    await page.getByRole("link", { name: "Fill in: A manual" }).click();
    await expect(page.getByLabel("Document kind")).toBeFocused();
    await page.getByLabel("Nameplate photo").scrollIntoViewIfNeeded();
    await expect(page.getByLabel("Nameplate photo")).toBeVisible();
    await page.getByRole("region", { name: "Line record completeness" }).scrollIntoViewIfNeeded();
    expect(await fits()).toBe(true);
  });
});
