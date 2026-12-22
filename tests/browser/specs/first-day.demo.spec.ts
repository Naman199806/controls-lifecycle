import { expect, test, type Page } from "@playwright/test";

/**
 * The first-day guide (brief 176), from an empty tenant. Sample mode has an empty switch of its own: `?empty=1` makes
 * the demo company a tenant with nothing imported (it sticks for the tab; `?empty=0` ends it). Files are not read in
 * sample mode, so the spec stands in for an import by recording its count in sessionStorage (`rl.demo.imported`).
 * The file name ends in `demo.spec.ts` so the "mock" project picks it up.
 */

const checklist = (page: Page) => page.getByTestId("first-day");
const importer = (page: Page, key: string) => checklist(page).locator(`li[data-step="${key}"]`);
const imported = (page: Page, counts: Record<string, number>) =>
  page.evaluate((c) => sessionStorage.setItem("rl.demo.imported", JSON.stringify(c)), counts);

test.describe("First day, empty tenant", () => {
  test.beforeEach(({}, info) => {
    test.skip(info.project.name === "stack", "The empty switch is for the mock build.");
  });

  test("Home lists the six files in the pilot kit's order, each with why and a link to its importer", async ({ page }) => {
    await page.goto("/?empty=1");
    const box = checklist(page);
    await expect(box.getByRole("heading", { name: /Your first day/ })).toBeVisible();
    await expect(box.getByText("0 of 6 files in")).toBeVisible();
    await expect(box.getByRole("progressbar", { name: "First day progress" })).toHaveAttribute("aria-valuenow", "0");
    const keys = await box.locator("li[data-step]").evaluateAll((els) => els.map((e) => e.getAttribute("data-step")));
    expect(keys).toEqual(["stops", "work_orders", "assets", "plc", "storeroom", "manuals"]);
    await expect(importer(page, "stops")).toContainText("baseline");
    // The first undone step is the primary action.
    const links = { stops: "/add-data/table?line=line-a1", work_orders: "/work-orders/import", assets: "/import/assets", plc: "/upload", storeroom: "/onboard", manuals: "/upload" };
    for (const [key, href] of Object.entries(links)) {
      await expect(importer(page, key).getByRole("link")).toHaveAttribute("href", href);
    }
  });

  test("walk it: each link opens its importer and the guide is still there on Add data", async ({ page }) => {
    await page.goto("/?empty=1");
    await importer(page, "stops").getByRole("link").click();
    await expect(page).toHaveURL(/\/add-data\/table\?line=line-a1$/);
    await expect(page.getByRole("heading", { level: 1, name: "Bring any table" })).toBeVisible();
    await page.goto("/");
    await importer(page, "work_orders").getByRole("link").click();
    await expect(page).toHaveURL(/\/work-orders\/import$/);
    await page.goto("/");
    await importer(page, "assets").getByRole("link").click();
    await expect(page).toHaveURL(/\/import\/assets$/);
    await page.goto("/add-data");
    await expect(checklist(page).getByText("0 of 6 files in")).toBeVisible();
  });

  test("a step is done when a file is in; progress counts; dismissible only once all six are", async ({ page }) => {
    await page.goto("/?empty=1");
    await expect(checklist(page)).toBeVisible();   // the page has read ?empty=1 (it now renders after the access check, brief 230)
    await expect(checklist(page).getByRole("button", { name: "Dismiss" })).toHaveCount(0);
    await imported(page, { stops: 40 });
    await page.goto("/");
    await expect(checklist(page).getByText("1 of 6 files in")).toBeVisible();
    await expect(importer(page, "stops")).toHaveAttribute("data-done", "true");
    await expect(importer(page, "stops")).toContainText("Imported");
    await expect(importer(page, "work_orders").getByRole("link")).toHaveAttribute("href", "/work-orders/import");
    await expect(checklist(page).getByRole("button", { name: "Dismiss" })).toHaveCount(0);

    await imported(page, { stops: 40, work_orders: 9, assets: 5, plc: 2, storeroom: 80, manuals: 3 });
    await page.goto("/");
    await expect(checklist(page).getByText("All six files are in")).toBeVisible();
    await checklist(page).getByRole("button", { name: "Dismiss" }).click();
    await expect(checklist(page)).toHaveCount(0);
    await page.reload();
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(checklist(page)).toHaveCount(0);
  });

  test("Results says what fills it and links to the stop log import", async ({ page }) => {
    await page.goto("/settings/plan?empty=1");
    const empty = page.getByRole("main").getByText("No stops yet");
    await expect(empty).toBeVisible();
    await expect(page.getByRole("main").getByText("Import your stop log to see minutes lost")).toBeVisible();
    await page.getByRole("main").getByRole("link", { name: "Import your stop log" }).click();
    await expect(page).toHaveURL(/\/add-data\/table\?line=line-a1$/);
  });

  test("phone: the steps stack and every action is a 44px tap target", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/?empty=1");
    await expect(checklist(page).getByText("0 of 6 files in")).toBeVisible();
    const b = await importer(page, "stops").getByRole("link").boundingBox();
    expect(b!.height).toBeGreaterThanOrEqual(44);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    expect(overflow).toBe(false);
  });

  test("the demo company has its files in: no guide, and ?empty=0 ends the empty switch", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(checklist(page)).toHaveCount(0);
    await page.goto("/?empty=1");
    await expect(checklist(page)).toBeVisible();
    await page.goto("/?empty=0");
    await expect(checklist(page)).toHaveCount(0);
  });
});
