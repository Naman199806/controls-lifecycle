import { expect, test } from "@playwright/test";

/**
 * Guided pilot flow (brief 71) on the offline mock build: company -> plant and line -> first data
 * (PLC project sample) -> "Your first report" -> the plant risk report. Sign-up is skipped in mock
 * mode (no Supabase). The file name ends in `demo.spec.ts` so the "mock" project picks it up.
 */

test.describe("guided pilot flow", () => {
  test.beforeEach(({}, info) => {
    test.skip(info.project.name === "stack", "The pilot flow creates a company; it runs on the mock build only.");
  });

  test("sign-up to first risk report in one sitting", async ({ page }) => {
    await page.goto("/onboarding");
    await expect(page.getByRole("heading", { name: "Set up your workspace" })).toBeVisible();

    // Step 1: company. The form restores saved progress in an effect and is faded out until then (aria-busy): typing before
    // that gets overwritten, so wait for the form to be live.
    await expect(page.locator('[aria-busy="false"]')).toBeVisible();
    await page.getByLabel("Company name").fill("Pilot Plastics");
    await page.getByRole("button", { name: "Create company" }).click();

    // Step 2: AI starts off (brief 323). The step says what is sent and to whom, and takes "not now".
    await expect(page.getByRole("heading", { name: "Do you want AI turned on?" })).toBeVisible();
    await expect(page.getByText("Who it is sent to")).toBeVisible();
    await expect(page.getByText(/OpenAI or Anthropic/)).toBeVisible();
    await page.getByRole("button", { name: "Not now" }).click();

    // Step 3: plant and line
    await page.getByRole("main").getByRole("textbox", { name: "Plant", exact: true }).fill("Dayton Molding");
    await page.getByRole("main").getByRole("textbox", { name: "Line", exact: true }).fill("Press line 1");
    await page.getByRole("button", { name: "Continue" }).click();

    // Step 4: three cards, each says what file it needs and where it comes from
    await expect(page.getByRole("heading", { name: "Add your first data" })).toBeVisible();
    const cards = page.getByRole("radiogroup", { name: "What to start from" });
    await expect(cards.getByRole("radio")).toHaveCount(3);
    await expect(cards.getByRole("radio", { name: /Asset list.*Maximo, SAP PM, Fiix/ })).toBeVisible();
    await expect(cards.getByRole("radio", { name: /PLC project.*Studio 5000, TIA Portal, GX Works2/ })).toBeVisible();
    await expect(cards.getByRole("radio", { name: /OEM manual/ })).toBeVisible();

    // Asset list links into the import page with the new plant preselected.
    await cards.getByRole("radio", { name: /Asset list/ }).click();
    await expect(page.getByRole("link", { name: "Open asset list import" })).toHaveAttribute("href", /^\/import\/assets\?plant=/);

    // OEM manual: pick or create a machine, then its Manuals tab.
    await cards.getByRole("radio", { name: /OEM manual/ }).click();
    await page.getByRole("combobox", { name: /^Machine/ }).selectOption({ label: "New machine…" });
    await page.getByLabel("New machine name").fill("Palletizer 2");
    await page.getByRole("button", { name: "Create machine" }).click();
    await expect(page.getByRole("link", { name: "Open the Manuals tab" })).toHaveAttribute("href", /^\/machines\/[^/]+\/manuals$/);

    // PLC project: the sample controller imports inside the wizard.
    await cards.getByRole("radio", { name: /PLC project/ }).click();
    await page.getByRole("button", { name: "Try sample file" }).click();
    await expect(page.getByText("Import complete")).toBeVisible();
    await page.getByRole("button", { name: "See your first report" }).first().click();

    // Step 5: counts, Unknown explained, export, what to do next
    const report = page.getByTestId("first-report");
    await expect(report.getByRole("heading", { name: "Your first report: Dayton Molding" })).toBeVisible();
    const counts = report.getByLabel("Report counts");
    for (const label of ["Machines", "Parts", "End of Life", "Discontinued", "Unknown"]) {
      await expect(counts.getByText(label, { exact: true })).toBeVisible();
    }
    await expect(report.getByText(/Unknown means not researched yet/)).toBeVisible();
    await expect(report.getByRole("link", { name: "Open risk report" })).toBeVisible();
    await expect(report.getByRole("heading", { name: "What to do next" })).toBeVisible();
    for (const next of ["Review AI suggestions", "Add your storeroom list", "Add work orders"]) {
      await expect(report.getByText(next)).toBeVisible();
    }

    // The plant risk report opens with the imported parts.
    await report.getByRole("link", { name: "Open the plant risk report" }).click();
    await expect(page).toHaveURL(/\/reports\/plant\/[^/]+$/);
    await expect(page.getByText("1756-L61").first()).toBeVisible();
  });
});
