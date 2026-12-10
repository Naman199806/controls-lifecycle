import { expect, test, type Page } from "@playwright/test";
import { demoData, TINY_PNG } from "../fixtures/demo-data";

/**
 * docs/demo-script.md, step by step. Runs on the "mock" project (offline web build) and, with
 * DEMO_STACK=1, on the "stack" project (make up + seed_demo.py). Selectors are roles and visible text.
 */

const main = (page: Page) => page.getByRole("main");

async function openFillerMachine(page: Page, d: ReturnType<typeof demoData>) {
  await page.goto("/plants");
  await expect(page.getByRole("heading", { level: 1, name: "Plants" })).toBeVisible();
  await main(page).getByRole("link", { name: d.plant, exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: d.plant })).toBeVisible();

  await main(page).getByRole("link", { name: new RegExp(`^${escape(d.line)}`) }).click();
  await expect(page.getByRole("heading", { level: 1, name: d.line })).toBeVisible();

  // Brief 143: Line › Equipment lists the machines beside the selected one; "Open machine" goes down a level.
  await page.getByRole("navigation", { name: "Line sections" }).filter({ visible: true }).getByRole("link", { name: "Equipment" }).click();
  await main(page).getByRole("button", { name: new RegExp(escape(d.machine)) }).first().click();
  await main(page).getByRole("region", { name: d.machine }).getByRole("link", { name: "Open machine" }).click();
  await expect(page.getByRole("heading", { level: 1, name: d.machine })).toBeVisible();
  // The devices with risk and spare coverage are on Parts and documents › PLC program.
  await page.getByRole("navigation", { name: "Machine sections" }).filter({ visible: true }).getByRole("link", { name: "Parts and documents" }).click();
  await page.getByRole("navigation", { name: "Parts and documents pages" }).filter({ visible: true }).getByRole("link", { name: "PLC program" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "What is in this machine's PLC program?" })).toBeVisible();
}

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

test.describe("investor demo", () => {
  test("plants -> line -> filler machine: devices with risk and spare coverage", async ({ page }, info) => {
    const d = demoData(info.project.name);
    await openFillerMachine(page, d);

    const crumbs = page.getByRole("navigation", { name: "Breadcrumb" });
    await expect(crumbs.getByRole("link", { name: d.plant })).toBeVisible();
    await expect(crumbs.getByRole("link", { name: d.line })).toBeVisible();

    // Devices table with a Risk column, scored by the deterministic engine.
    const table = page.getByRole("table").filter({ has: page.getByRole("columnheader", { name: /Catalog no\./ }) });
    await expect(table.getByRole("columnheader", { name: /Risk/ })).toBeVisible();
    await expect(table.getByRole("link", { name: d.noSpareDevice, exact: true })).toBeVisible();
    const riskCell = table.getByRole("row").filter({ has: page.getByRole("link", { name: d.noSpareDevice, exact: true }) }).getByRole("cell").last();
    await expect(riskCell).toHaveText(/^\d+\D*(critical|high|medium|low)$/i);

    // Spare coverage: exactly one series mismatch, and at least one device with no spare (under "Show details").
    await page.locator("summary").filter({ hasText: "Risk, spare coverage and sub-assemblies" }).click();
    await expect(page.getByText(/· 1 series mismatch · [1-9]\d* with no spare/)).toBeVisible();
    const mismatchRow = table.getByRole("row").filter({ has: page.getByRole("link", { name: d.seriesMismatchDevice, exact: true }) });
    await expect(mismatchRow.getByText(/Series mismatch: has \/[A-Z]/)).toBeVisible();
    const noSpareRow = table.getByRole("row").filter({ has: page.getByRole("link", { name: d.noSpareDevice, exact: true }) });
    await expect(noSpareRow.getByText("No spare", { exact: true })).toBeVisible();

    // Selecting a row opens the replacement check beside the table.
    await noSpareRow.getByRole("cell").first().click();
    await expect(page.getByRole("button", { name: "Check", exact: true })).toBeVisible();
  });

  test("device page: cited rule verdict and migration plan", async ({ page }, info) => {
    const d = demoData(info.project.name);
    await openFillerMachine(page, d);
    await main(page).getByRole("table").getByRole("link", { name: d.noSpareDevice, exact: true }).click();

    await expect(page.getByRole("heading", { level: 1, name: d.deviceCatalog })).toBeVisible();
    await expect(page.getByRole("tablist", { name: "Device sections" })).toBeVisible();

    // Replacement check: like-for-like part -> rule verdict with a cited rule and source link.
    await page.getByRole("tab", { name: /Replacement/ }).click();
    const check = page.getByRole("tabpanel").filter({ has: page.getByRole("heading", { name: "Check a replacement" }) });
    await expect(check.getByLabel("Catalog number")).toHaveValue(d.deviceCatalog);
    await check.getByRole("button", { name: "Check", exact: true }).click();
    const result = check.locator("[aria-live=polite]");
    await expect(result.getByText("Rule verdict:")).toBeVisible();
    await expect(result.getByRole("heading", { name: "Cited rules" })).toBeVisible();
    await expect(result.getByRole("listitem").getByRole("link").first()).toHaveAttribute("href", /^https?:\/\//);

    // Migration plan: ranked candidates with rule verdicts, plus the AI plan or the "unavailable" note.
    await page.getByRole("tab", { name: "Migration plan" }).click();
    await page.getByRole("button", { name: "Plan migration" }).click();
    await expect(page.getByLabel("Candidate catalog numbers")).toHaveValue(d.successors.join(", "));
    await page.getByRole("button", { name: "Rank candidates" }).click();

    const doc = page.getByRole("article");
    await expect(doc.getByRole("heading", { name: "Candidates" })).toBeVisible();
    const ranked = doc.getByRole("table").getByRole("row").filter({ hasText: "Rule verdict:" });
    await expect(ranked).toHaveCount(d.successors.length);
    for (const s of d.successors) await expect(doc.getByRole("table").getByText(s, { exact: true })).toBeVisible();
    await expect(doc.getByText(/AI suggestion · needs review|AI plan unavailable/).first()).toBeVisible();
    // The UI never lets AI text claim a part is compatible: verdicts only appear as "Rule verdict".
    await expect(doc.getByText("Verdict comes from cited rules; the plan text is AI-written and cannot change a verdict.")).toBeVisible();
  });

  test("capture page renders the proposal form", async ({ page }, info) => {
    test.skip(info.project.name === "stack", "Needs an AI provider on the stack; covered in mock mode.");
    await page.goto("/capture");
    await expect(page.getByRole("heading", { level: 1, name: "Capture nameplate" })).toBeVisible();
    // A file picked before the page has hydrated is lost (no React handler yet): pick it again until it is read.
    await expect(async () => {
      await page.getByLabel("Nameplate image from library").setInputFiles({ name: "plate.png", mimeType: "image/png", buffer: TINY_PNG });
      await expect(page.getByText("AI suggestion · needs review")).toBeVisible({ timeout: 3_000 });
    }).toPass({ timeout: 20_000 });
    await expect(page.getByRole("img", { name: "Uploaded nameplate" })).toBeVisible();
    await expect(page.getByRole("textbox").first()).toBeVisible();
    await expect(page.getByRole("textbox", { name: /Manufacturer/ })).toHaveValue("Rockwell Automation");
    await expect(page.getByText(/Low confidence/).first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Retake" })).toBeVisible();
    await expect(page.getByRole("button", { name: /Save to machine/ })).toBeVisible();
  });
});
