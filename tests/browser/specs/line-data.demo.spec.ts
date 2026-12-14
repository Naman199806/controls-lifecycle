import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 199: connect a line's data from the app. Mock project (sample mode: the line simulator's tags and values).
 * The file name ends in `demo.spec.ts` so the "mock" project picks it up.
 */
test.beforeEach(({}, info) => { test.skip(info.project.name === "stack", "Sample tags are for the mock build."); });

const noSideScroll = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth);

async function addSource(page: Page, name: string) {
  await page.goto("/lines/line-a1/data");
  await expect(page.getByRole("heading", { level: 1, name: "Connect the line's data" })).toBeVisible();
  await page.getByRole("textbox", { name: "Source name" }).filter({ visible: true }).fill(name);
  await page.getByRole("button", { name: "Add source" }).filter({ visible: true }).click();
  const row = page.getByTestId("source-row").filter({ hasText: name });
  await expect(row).toBeVisible();
  return row;
}

test("add a source, test it, and see the read-only label", async ({ page }) => {
  await expect(async () => {
    await page.goto("/lines/line-a1/data");
    await expect(page.getByTestId("read-only-label").filter({ visible: true }).first()).toHaveText("Read-only connection");
  }).toPass();
  await expect(page.getByText("Sample data").filter({ visible: true }).first()).toBeVisible();
  const row = await addSource(page, "Line 1 test broker");
  await row.getByRole("button", { name: "Test" }).click();
  await expect(row.getByTestId("test-result")).toContainText("Connected read-only. Found");
  await expect(page.locator("body")).not.toContainText(/Traceback|TypeError/);
});

test("a password in the name is refused before any request", async ({ page }) => {
  await page.goto("/lines/line-a1/data");
  await page.getByRole("textbox", { name: "Source name" }).filter({ visible: true }).fill("kep password=hunter2");
  await expect(page.getByText(/holds a password or token/).filter({ visible: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Add source" }).filter({ visible: true })).toBeDisabled();
});

test("map signals, preview live values for 30 s, and see the checklist", async ({ page }) => {
  test.setTimeout(90_000);
  const row = await addSource(page, "Line 1 mapping broker");
  await row.getByRole("button", { name: "Test" }).click();
  await row.getByRole("button", { name: /Map signals|Mapping this/ }).click();
  const slots = page.getByTestId("machine-slots").filter({ visible: true }).first();
  await expect(slots).toBeVisible();

  // Nothing mapped: the checklist says what is missing, in the brief's words.
  await expect(page.getByTestId("checklist").filter({ visible: true })).toContainText(/Availability: needs a State tag/);

  await page.getByRole("button", { name: "Fill from names" }).click();
  // Good count picked, so the ideal rate is asked for and saving is blocked until it is entered.
  await expect(page.getByText(/enter the ideal cycle time/).filter({ visible: true }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Save mapping" })).toBeDisabled();
  for (const box of await page.getByRole("textbox", { name: /ideal cycle time/ }).filter({ visible: true }).all()) await box.fill("0.4");
  await expect(page.getByRole("button", { name: "Save mapping" })).toBeEnabled();

  // Live values for 30 s before trusting them.
  await page.getByRole("button", { name: "Preview 30 s" }).click();
  const live = page.getByTestId("preview-row").filter({ visible: true });
  await expect(live.first()).toHaveAttribute("data-state", "live");
  await expect(page.getByTestId("preview-summary")).toContainText(/tags gave a value/, { timeout: 45_000 });

  await page.getByRole("button", { name: "Save mapping" }).click();
  await expect(page.getByText(/Mapping saved. KPIs stay off/).filter({ visible: true })).toBeVisible();
  const list = page.getByTestId("checklist").filter({ visible: true });
  await expect(list).toContainText("Availability: ready.");
  await expect(list).toContainText("Performance: ready.");
  await expect(list).toContainText("Quality: ready.");
});

test.describe("phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("add and test a source on a 390 px screen without side scroll", async ({ page }) => {
    const row = await addSource(page, "Phone test source");
    await row.getByRole("button", { name: "Test" }).click();
    await expect(row.getByTestId("test-result")).toBeVisible();
    expect(await noSideScroll(page)).toBe(true);
    await row.getByRole("button", { name: /Map signals|Mapping this/ }).click();
    await expect(page.getByTestId("machine-slots").filter({ visible: true }).first()).toBeVisible();
    expect(await noSideScroll(page)).toBe(true);
    const box = await page.getByRole("button", { name: "Fill from names" }).boundingBox();
    expect(box!.height).toBeGreaterThanOrEqual(36);
  });
});
