import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 196: add a line, step by step (offline mock data, like the other create flows; the name ends in
 * "create-flows" so the mock project's testMatch runs it). Wizard end to end, resume, CSV import, template copy,
 * sample line, the line map on the overview, and a phone at 390 px.
 */
async function startLine(page: Page, name: string, way?: RegExp, copyOf?: string) {
  await page.goto("/plants/plant-toledo");
  await page.getByRole("link", { name: "Add line" }).click();
  await expect(page).toHaveURL(/\/lines\/new\?plant=plant-toledo/);
  await page.getByLabel("Line name").fill(name);
  if (way) await page.getByRole("radio", { name: way }).check();
  if (copyOf) await page.getByLabel("Line to copy").selectOption({ label: copyOf });
  await page.getByRole("button", { name: "Create the line and start" }).click();
  await expect(page.getByRole("heading", { level: 1, name: `Set up ${name}` })).toBeVisible();
}

async function addStation(page: Page, name: string) {
  await page.getByLabel("Add a station").fill(name);
  await page.getByRole("button", { name: "Add station" }).click();
  await expect(page.getByLabel(/^Station \d+ name$/).last()).toHaveValue(name);
}

test.describe("add a line, step by step", () => {
  test("create line, stations, machines, people, check and finish; the line map shows on the overview", async ({ page }) => {
    await startLine(page, "Bottling wizard line");
    // 1. basics
    await page.getByLabel("Product(s)").fill("Water 500 ml, Juice 1 l");
    await page.getByLabel("Shift pattern").selectOption("2x8");
    await page.getByLabel("Ideal rate (units per minute)").fill("600");
    await page.getByRole("button", { name: "Use breaks and changeover" }).click();
    await page.getByRole("button", { name: "Save and continue" }).click();
    // 2. stations: add, reorder, bottleneck
    await expect(page.getByRole("heading", { name: "2. Stations" })).toBeVisible();
    await addStation(page, "Capper");
    await addStation(page, "Filler");
    await addStation(page, "Labeler");
    await page.getByRole("button", { name: "Move Filler up" }).click();
    await expect(page.getByLabel(/^Station 1 name$/)).toHaveValue("Filler");
    await page.getByRole("radio", { name: "Filler is the bottleneck" }).click();
    await expect(page.getByRole("radio", { name: "Filler is the bottleneck" })).toBeChecked();
    await expect(page.getByTestId("line-map").locator('[data-bottleneck="true"]')).toHaveAttribute("data-station", "Filler");
    // a duplicate name is refused in words
    await page.getByLabel("Add a station").fill("filler");
    await page.getByRole("button", { name: "Add station" }).click();
    await expect(page.getByText("There is already a station called filler.")).toBeVisible();
    await page.getByRole("button", { name: "Continue to machines" }).click();
    // 3. machines: two on one station, details, vendor in full, catalog number tidied
    await expect(page.getByRole("heading", { name: "3. Machines" })).toBeVisible();
    await page.getByRole("button", { name: "Add a machine to Filler" }).click();
    await page.getByLabel("Machine name").fill("Filler PLC");
    await page.getByLabel("Vendor").fill("rockwell");
    await page.getByLabel("Model").fill("ControlLogix L61");
    await page.getByLabel("Catalog number").fill("1756-l61");
    await page.getByLabel("Install year").fill("2014");
    await page.getByLabel("Criticality").selectOption("A");
    await page.getByRole("button", { name: "Add to Filler" }).click();
    await expect(page.getByTestId("machine-row").filter({ hasText: "Filler PLC" })).toContainText("Rockwell Automation · ControlLogix L61 · 1756-L61");
    await page.getByLabel("Machine name").fill("Filler 1");
    await page.getByRole("button", { name: "Add to Filler" }).click();
    await expect(page.getByTestId("machine-row")).toHaveCount(2);
    await page.getByRole("button", { name: "Continue to people" }).click();
    // 4. people
    await page.getByLabel("Line owner").fill("Olga Owner");
    await page.getByLabel("Maintenance lead").fill("Tom Tech");
    await page.getByRole("button", { name: "Save and continue" }).click();
    // 5. check: set and missing, each with a link back; finish
    await expect(page.getByRole("heading", { name: "5. Check and finish" })).toBeVisible();
    await expect(page.getByTestId("check-owner")).toHaveAttribute("data-done", "true");
    await expect(page.getByTestId("check-empty_stations")).toHaveAttribute("data-done", "false");
    await expect(page.getByTestId("check-machine_details")).toHaveAttribute("data-done", "false");
    await page.getByRole("link", { name: /Every station has a machine: go to Machines/ }).click();
    await expect(page.getByRole("heading", { name: "3. Machines" })).toBeVisible();
    await page.getByRole("button", { name: "Continue to people" }).click();
    await page.getByRole("button", { name: "Save and continue" }).click();
    await page.getByRole("button", { name: "Finish setup" }).click();
    await expect(page.getByRole("button", { name: "Finished" })).toBeDisabled();
    // the line overview shows the map
    await page.getByRole("link", { name: "Open the line" }).first().click();
    await expect(page.getByRole("heading", { name: "Line map" })).toBeVisible();
    await expect(page.locator(`[data-testid="line-map"]:visible [data-bottleneck="true"]`)).toHaveAttribute("data-station", "Filler");
  });

  test("leave and resume: the wizard reopens where you stopped; any step can be reopened later", async ({ page }) => {
    await startLine(page, "Resume line");
    await page.getByLabel("Product(s)").fill("Water");
    await page.getByRole("button", { name: "Save and continue" }).click();
    await addStation(page, "Filler");
    await page.goto("/plants/plant-toledo");
    await page.goto("/lines/new?plant=plant-toledo");
    await expect(page.getByText("Pick up where you left off")).toBeVisible();
    await page.getByRole("link", { name: "Continue" }).first().click();
    await expect(page.getByRole("heading", { name: "2. Stations" })).toBeVisible();
    await expect(page.getByLabel("Station 1 name")).toHaveValue("Filler");
    await page.goto(page.url().replace(/\?.*$/, "") + "?step=1");
    await expect(page.getByLabel("Product(s)")).toHaveValue("Water");
  });

  test("import an asset list from CSV; problems are named, not guessed", async ({ page }) => {
    await startLine(page, "Imported line");
    await page.getByRole("button", { name: "Save and continue" }).click();
    await page.getByRole("button", { name: "Import stations and machines from a list" }).click();
    await page.getByLabel("Or paste the list here").fill("Machine,Vendor\nFiller 1,Krones AG");
    await expect(page.getByText("No station column found")).toBeVisible();
    await expect(page.getByRole("button", { name: /^Add \d* ?machines$/ })).toBeDisabled();
    await page.getByLabel("Or paste the list here").fill("Area;Equipment;Manufacturer;Part Number;Year;Class\nFiller;Filler 1;Siemens;6es7 315-2eh14-0ab0;2014;A\nFiller;Filler 2;;;;\nCapper;Capper 1;;;2019;B\n");
    await expect(page.getByText(/3 machines on 2 stations found/)).toBeVisible();
    await page.getByRole("button", { name: "Add 3 machines" }).click();
    await expect(page.getByText("Added 3 machines.")).toBeVisible();
    await expect(page.getByLabel("Station 1 name")).toHaveValue("Filler");
    await expect(page.getByLabel("Station 2 name")).toHaveValue("Capper");
    await page.getByRole("button", { name: "Continue to machines" }).click();
    await expect(page.getByTestId("machine-row").filter({ hasText: "Filler 1" })).toContainText("Siemens · 6ES7 315-2EH14-0AB0");
  });

  test("sample packaging line is labelled sample; a copy of a line takes its stations and machines", async ({ page }) => {
    await startLine(page, "Sample line", /Start from the sample packaging line/);
    await expect(page.getByText("sample packaging line", { exact: false }).first()).toBeVisible();
    await page.goto(page.url().replace(/\?.*$/, "") + "?step=2");
    await expect(page.getByLabel(/^Station \d+ name$/)).toHaveCount(6);
    await expect(page.getByRole("radio", { name: "Filler is the bottleneck" })).toBeChecked();
    await startLine(page, "Copied line", /Copy an existing line/, "Sample line");
    await page.goto(page.url().replace(/\?.*$/, "") + "?step=2");
    await expect(page.getByLabel(/^Station \d+ name$/)).toHaveCount(6);
  });

  test("phone 390 px: one column, step counter, nothing wider than the screen", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await startLine(page, "Phone line");
    await expect(page.getByText("Step 1 of 5: Line basics")).toBeVisible();
    await page.getByRole("button", { name: "Save and continue" }).click();
    await addStation(page, "Filler");
    await addStation(page, "Capper");
    for (const url of [page.url()]) expect(url).toContain("step=2");
    const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(over).toBeLessThanOrEqual(1);
    const small = await page.evaluate(() => [...document.querySelectorAll("main button, main input:not([type=radio]):not(.sr-only), main select")]
      .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.height < 36; }).length);
    expect(small).toBe(0);
  });
});
