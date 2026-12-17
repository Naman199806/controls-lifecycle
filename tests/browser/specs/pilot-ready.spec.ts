import { expect, test, type Page } from "@playwright/test";
import { resolve } from "node:path";

/**
 * Brief 243: a pilot plant connected in a week. Mock project (offline web build, synthetic sample).
 * The import starts from a template and a second file from the same source reuses the saved columns; the checklist shows
 * pass or fail, the number and the fix for each of six rules; locking the baseline turns the last line green; the
 * read-only proof lists every connection as read; 390px has no sideways scroll.
 */

const PERSONA_KEY = "cl.persona.v1";
const FIXTURES = resolve(__dirname, "..", "..", "fixtures", "pilot_ready");

async function as(page: Page) {
  await page.addInitScript(([pk]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona: "controls", home_line_id: "line-a1" }));
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [PERSONA_KEY] as const);
}

test.describe("import with a template and a saved mapping @ 1440", () => {
  test("a template fills the source name, and the second file from that source asks nothing", async ({ page }) => {
    await as(page);
    await page.goto("/add-data/table?line=line-a1");
    await page.getByLabel("Start from a template").selectOption("fiix");
    await expect(page.getByLabel("Source name")).toHaveValue("Fiix work orders");
    await expect(page.getByText("How to export:")).toBeVisible();

    const file = resolve(FIXTURES, "fiix_work_orders.csv");
    await page.locator('input[type="file"]').setInputFiles(file);
    await page.getByRole("button", { name: "Read table" }).click();
    await expect(page.getByRole("heading", { name: "2. Check each column" })).toBeVisible();
    await page.getByRole("checkbox", { name: /I checked each column/ }).check();
    await page.getByRole("button", { name: /^Import \d+ rows?$/ }).click();
    await expect(page.getByRole("heading", { name: "Imported" })).toBeVisible();
    await expect(page.getByText(/Your columns are saved for "Fiix work orders"/)).toBeVisible();

    await page.goto("/add-data/table?line=line-a1");
    await page.getByLabel("Start from a template").selectOption("fiix");
    await page.locator('input[type="file"]').setInputFiles(file);
    await page.getByRole("button", { name: "Read table" }).click();
    await expect(page.getByText(/Same columns as the last import of "Fiix work orders"/)).toBeVisible();
    await expect(page.getByText(/Nothing to confirm/)).toBeVisible();
    await page.getByRole("button", { name: /^Import \d+ rows?$/ }).click();
    await expect(page.getByText("Imported with the saved columns; nothing to confirm.")).toBeVisible();
  });

  test("every starter template is offered", async ({ page }) => {
    await as(page);
    await page.goto("/add-data/table?line=line-a1");
    await expect(page.getByLabel("Start from a template").locator("option")).toHaveCount(9);
    const options = await page.getByLabel("Start from a template").locator("option").allTextContents();
    for (const name of ["MaintainX work orders", "Fiix work orders", "UpKeep work orders", "Limble tasks", "SAP PM orders",
      "MES downtime report (CSV)", "MES downtime report (Excel)", "Generic SQL view"]) expect(options).toContain(name);
  });
});

test.describe("pilot ready checklist @ 1440", () => {
  test("each line shows pass or fail, the number and the fix; locking the baseline makes it ready", async ({ page }) => {
    await as(page);
    await page.goto("/go-live/pilot-ready");
    await expect(page.getByRole("heading", { level: 1, name: "Pilot ready" })).toBeVisible();
    await expect(page.getByText("1 of 3 lines pilot ready.")).toBeVisible();
    const lines = page.getByTestId("pilot-lines");
    await expect(lines.locator("li")).toHaveCount(3);
    await expect(lines.locator('[data-line="Line 3"]')).toContainText("First verified win: Found the repeat Filler jam");
    await expect(lines.locator('[data-line="Line 5"]')).toContainText("No data yet");

    await lines.locator('[data-line="Line 4"]').getByRole("button", { name: "Checklist" }).click();
    const box = page.getByTestId("pilot-ready-checklist");
    await expect(box.locator("[data-item]")).toHaveCount(6);
    await expect(box.locator('[data-item="reason_coverage"]')).toContainText("Fail");
    await expect(page.getByTestId("number-reason_coverage")).toHaveText("64% of 310 stops have a reason");
    await expect(box.locator('[data-item="reason_coverage"]')).toContainText("Fix: Map the reason column");
    await expect(box.locator('[data-item="stop_days"]')).toContainText("Pass");
    await expect(box.getByText("3 of 6 ready")).toBeVisible();
  });

  test("the baseline can be locked from the checklist", async ({ page }) => {
    await as(page);
    await page.goto("/go-live/pilot-ready");
    await page.getByTestId("pilot-lines").locator('[data-line="Line 4"]').getByRole("button", { name: "Checklist" }).click();
    await page.getByRole("button", { name: "Lock baseline" }).click();
    await expect(page.getByTestId("pilot-ready-checklist").locator('[data-item="baseline"]')).toContainText("Pass");
  });
});

test.describe("read-only proof @ 1440", () => {
  test("lists each connection with direction read and what it reads", async ({ page }) => {
    await as(page);
    await page.goto("/go-live/pilot-ready/read-only");
    await expect(page.getByRole("heading", { level: 1, name: "What we read from your plant" })).toBeVisible();
    await expect(page.getByTestId("read-only-statement")).toContainText("never writes to it");
    const c = page.locator("[data-connection]").first();
    await expect(c).toContainText("Direction: read");
    await expect(c).toContainText("ns=2;s=Filler.Run");
    await expect(c).toContainText("Writes none.");
  });
});

test.describe("pilot ready @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });
  test("no sideways scroll", async ({ page }) => {
    await as(page);
    for (const url of ["/go-live/pilot-ready", "/go-live/pilot-ready/read-only"]) {
      await page.goto(url);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    }
  });
});
