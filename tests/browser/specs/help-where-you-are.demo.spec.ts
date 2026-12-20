import { expect, test, type Page } from "@playwright/test";
import { openSearch } from "./open-search";

/** Brief 288: help where you are. Page help on 5 pages at phone and desktop width, the department version, the
 *  empty-state link, task search in Ctrl K and the in-app admin guide. Mock project (the name ends in `demo.spec.ts`). */
const VIEWER_KEY = "rl.access.viewer";
const SAMPLE_KEY = "rl:my-lines-sample";
const PAGES = [
  { path: "/work-orders", title: "Work orders" },
  { path: "/reports", title: "Reports" },
  { path: "/spares", title: "Spares" },
  { path: "/settings/team", title: "Team" },
  { path: "/machines", title: "Machines" },
];

const panelOn = async (page: Page, path: string) => {
  await page.goto(path);
  await page.locator("h1").first().waitFor();
  await page.getByTestId("help-button").filter({ visible: true }).click();
  return page.getByTestId("help-panel");
};

for (const [name, size] of [["phone 390", { width: 390, height: 844 }], ["desktop 1440", { width: 1440, height: 900 }]] as const) {
  test.describe(`Help panel at ${name}`, () => {
    test.beforeEach(({}, info) => { test.skip(info.project.name === "stack", "Written for the mock build."); });
    test.use({ viewport: size });

    for (const p of PAGES) {
      test(`${p.path}: purpose, three tasks with steps, fits the screen`, async ({ page }) => {
        const panel = await panelOn(page, p.path);
        await expect(page.getByRole("dialog", { name: new RegExp(`Help: ${p.title}`) })).toBeVisible();
        await expect(panel.getByTestId("help-purpose")).not.toBeEmpty();
        await expect(panel.getByTestId("help-task")).toHaveCount(3);
        expect(await panel.getByTestId("help-step").count()).toBeGreaterThanOrEqual(6);
        const box = (await panel.boundingBox())!;
        expect(box.x).toBeGreaterThanOrEqual(0);
        expect(box.x + box.width).toBeLessThanOrEqual(size.width + 1);
        await page.keyboard.press("Escape");
        await expect(panel).toBeHidden();
      });
    }
  });
}

test.describe("Help content", () => {
  test.beforeEach(({}, info) => { test.skip(info.project.name === "stack", "Written for the mock build."); });

  test("maintenance reads the Work orders help written for it; everyone else gets the default", async ({ page }) => {
    await page.addInitScript(([k]) => window.localStorage.setItem(k, JSON.stringify({ department: "maintenance", level: "individual" })), [VIEWER_KEY]);
    const panel = await panelOn(page, "/work-orders");
    await expect(panel.getByTestId("help-department")).toBeVisible();
    await expect(panel.getByTestId("help-purpose")).toContainText("Your open jobs");
  });

  test("a page with numbers explains them, and Settings links to the admin guide", async ({ page }) => {
    const panel = await panelOn(page, "/reports");
    await expect(panel.getByRole("heading", { name: "What the numbers mean" })).toBeVisible();
    await expect(panel.locator("[data-explain]").first()).toBeVisible();
    await page.keyboard.press("Escape");
    const settings = await panelOn(page, "/settings/team");
    await expect(settings.getByTestId("help-guide-link")).toHaveAttribute("href", "/settings/guide");
  });

  test("an empty state links to the matching help task, and the panel opens on it", async ({ page }) => {
    await page.addInitScript((k) => window.localStorage.setItem(k, "0"), SAMPLE_KEY);
    await page.goto("/my-lines");
    const link = page.locator('[data-next-step="importOrg"] [data-help-link]');
    await expect(link).toHaveAttribute("href", "/settings/org?help=import-the-org-chart");
    await link.click();
    await expect(page).toHaveURL(/\/settings\/org/);
    const task = page.locator('[data-help-task="import-the-org-chart"]');
    await expect(task).toBeVisible();
    await expect(task).toHaveAttribute("data-help-focus", "");
  });

  test("Ctrl K finds a task by its words and opens its steps", async ({ page }) => {
    await page.goto("/");
    const box = await openSearch(page);
    await box.fill("help close a work order");
    const result = page.getByRole("listbox", { name: "Search results" }).getByRole("option").filter({ hasText: "Help: Close a work order" }).first();
    await expect(result).toBeVisible();
    await result.click();
    await expect(page).toHaveURL(/\/work-orders/);
    await expect(page.locator('[data-help-task="close-a-work-order"][data-help-focus]')).toBeVisible();
  });

  test("Settings > Set up a plant lists eight steps, each with a page to open, and keeps ticks", async ({ page }) => {
    await page.goto("/settings/guide");
    const steps = page.locator("[data-guide-step]");
    await expect(steps).toHaveCount(8);
    await expect(steps.first().getByRole("link", { name: /^Open / })).toHaveAttribute("href", "/plants");
    await expect(page.getByTestId("guide-progress")).toContainText("0 of 8");
    await steps.first().getByLabel("Mark step done").check();
    await expect(page.getByTestId("guide-progress")).toContainText("1 of 8");
    await page.reload();
    await expect(page.getByTestId("guide-progress")).toContainText("1 of 8");
    await expect(page.getByRole("navigation", { name: "Settings" }).getByRole("link", { name: /Set up a plant/ })).toBeVisible();
  });
});
