import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 168: every "create, then open it" button opens the record it made (a full page load, lib/open-created.ts),
 * because on Netlify Next's in-app fetch for a brand-new id was aborted (the URL changed, the old page stayed, the
 * button stuck busy). For each flow in mock mode: the new page shows its heading, no button is stuck busy, and
 * reloading that URL still shows the record (sample data kept in sessionStorage).
 * Flows that cannot create anything without the API (CAD part, DOE, FMEA, drafted-from-fix SOP) are covered by the
 * shared helper's unit test; they use the same helper.
 */
const BUSY = /^(Opening|Saving|Creating|Starting|Drafting|Building)\b/;

async function expectOpened(page: Page, url: RegExp, heading: RegExp) {
  await expect(page).toHaveURL(url);
  await expect(page.getByRole("heading", { name: heading }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: BUSY })).toHaveCount(0);
  await page.reload();
  await expect(page).toHaveURL(url);
  await expect(page.getByRole("heading", { name: heading }).first()).toBeVisible();
  await expect(page.locator("main").first()).not.toContainText(/not found/i);
}

test.describe("create flows open what they created", () => {
  test("incident", async ({ page }) => {
    await page.goto("/incidents/new");
    await page.getByLabel("What is wrong").fill("Capper jam brought up by the create-flows spec");
    await page.getByRole("button", { name: "Open incident" }).click();
    await expectOpened(page, /\/incidents\/inc-mock-\d+/, /Capper jam brought up by the create-flows spec/);
  });

  test("change request (MOC)", async ({ page }) => {
    await page.goto("/lines/line-a1/changes/new");
    await page.getByRole("textbox", { name: "Title" }).fill("Slow the starwheel for 1 l bottles");
    await page.getByLabel("Why is it needed?").fill("Fewer jams at the infeed");
    await page.getByLabel("Your name").fill("Erin Walsh");
    await page.getByRole("checkbox", { name: "Capper SC-400" }).check();
    await page.getByRole("button", { name: "Save draft" }).click();
    await expectOpened(page, /\/lines\/line-a1\/changes\/moc-/, /Slow the starwheel for 1 l bottles/);
  });

  test("SOP", async ({ page }) => {
    await page.goto("/lines/line-a1/sops");
    await page.getByRole("button", { name: /New SOP/ }).click();
    await page.getByRole("textbox", { name: "SOP title" }).fill("Replace the capper chuck");
    await page.getByRole("button", { name: "Create draft" }).click();
    await expectOpened(page, /\/lines\/line-a1\/sops\/sop-new-/, /Replace the capper chuck/);
  });

  test("copy a library item to my workspace", async ({ page }) => {
    await page.goto("/lines/line-a1/hub/main-air");
    await page.getByRole("button", { name: "Copy to my workspace" }).click();
    await expect(page).toHaveURL(/\/workspace\/items\//);
    const title = "Filler stops on low air pressure";
    const copy = page.getByText(title).or(page.locator(`input[value*="${title}"]`)).first();
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Draft");
    await expect(copy).toBeVisible();
    await expect(page.getByRole("button", { name: BUSY })).toHaveCount(0);
    await page.reload();
    await expect(copy).toBeVisible();
  });

  test("OEM publication", async ({ page }) => {
    await page.goto("/oem/publications/new");
    await page.getByRole("textbox", { name: "Title" }).fill("Check the infeed cam every 500 h");
    await page.getByRole("textbox", { name: /^Fault codes/ }).fill("E101 | Infeed jam | worn cam | replace the cam");
    await page.getByRole("button", { name: "Save draft" }).click();
    await expectOpened(page, /\/oem\/publications\/mock-new-/, /Check the infeed cam every 500 h/);
  });

  test("request for quote", async ({ page }) => {
    await page.goto("/sourcing/new");
    const lineSel = page.getByRole("combobox", { name: "Line" });
    await expect(lineSel.locator("option")).not.toHaveCount(0);
    await lineSel.selectOption({ index: 1 });
    await page.getByRole("checkbox", { name: /^Northline Automation/ }).check();
    await page.getByLabel("Catalog number", { exact: true }).fill("1756-L83E");
    await page.getByLabel("Manufacturer", { exact: true }).fill("Rockwell Automation");
    await page.getByRole("textbox", { name: /^Title/ }).fill("Spare controller for the filler");
    await page.getByRole("button", { name: "Create request for quote" }).click();
    await expectOpened(page, /\/sourcing\/rfq-demo-/, /Spare controller for the filler/);
  });
});
