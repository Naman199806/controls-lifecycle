import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 192: see where new users get stuck. Mock project (sample events + this browser's localStorage).
 * The file name ends in `demo.spec.ts` so the "mock" project picks it up.
 */

const step = (page: Page, key: string) => page.locator(`[data-testid="funnel-step"][data-step="${key}"]`).filter({ visible: true });
const announce = (page: Page, s: string) => page.evaluate((k) => window.dispatchEvent(new CustomEvent("cl:funnel", { detail: { step: k } })), s);

test.describe("Adoption funnel", () => {
  test.beforeEach(({}, info) => { test.skip(info.project.name === "stack", "Sample events are for the mock build."); });

  test("admin sees counts and drop-off, filters, and who is stuck by role and line", async ({ page }) => {
    await page.goto("/admin/adoption-funnel");
    await expect(step(page, "invited")).toBeVisible();
    const counts = await page.locator('[data-testid="funnel-step"]').evaluateAll((els) => els.map((e) => Number(e.getAttribute("data-count"))));
    expect(counts[0]).toBeGreaterThan(counts[5]);
    expect(counts).toEqual([...counts].sort((a, b) => b - a));
    await expect(step(page, "first_login")).toContainText("dropped");

    await step(page, "invited").click();
    const rows = page.getByTestId("stuck-row").filter({ visible: true });
    await expect(rows.first()).toBeVisible();
    await expect(rows.first()).toContainText(/Line \d/);
    expect(await page.getByRole("region", { name: "Stuck accounts" }).filter({ visible: true }).innerText()).not.toMatch(/@/);

    await page.getByLabel("Filter by role").filter({ visible: true }).selectOption("operator");
    const operators = Number(await step(page, "invited").getAttribute("data-count"));
    expect(operators).toBeGreaterThan(0);
    expect(operators).toBeLessThan(counts[0]);

    await step(page, "first_result_viewed").click();
    await expect(page.getByTestId("stuck-none")).toContainText("last step");
  });

  test("Was this easy? is asked once after the first upload, and the answer shows on the admin page", async ({ page }) => {
    await page.goto("/settings/product-analytics", { waitUntil: "networkidle" }); // announce after hydration
    await expect(page.getByRole("switch", { name: "Record product analytics" })).toBeChecked();
    await announce(page, "first_upload");
    const survey = page.getByTestId("ease-survey");
    await expect(survey).toBeVisible();
    await expect(survey.getByRole("button", { name: "Send" })).toBeDisabled();
    await survey.getByRole("radio", { name: "4" }).click();
    await survey.getByLabel("Comment (optional)").fill("Easy enough");
    await survey.getByRole("button", { name: "Send" }).click();
    await expect(survey.getByRole("status")).toContainText("Thanks");
    await survey.getByRole("button", { name: "Close" }).click();
    await announce(page, "first_upload");
    await expect(page.getByTestId("ease-survey")).toHaveCount(0);

    await page.goto("/admin/adoption-funnel");
    await expect(page.getByText("4.0 / 5")).toBeVisible();
  });

  test("the off switch records nothing and asks nothing", async ({ page }) => {
    await page.goto("/settings/product-analytics");
    await page.getByRole("switch", { name: "Record product analytics" }).uncheck();
    await expect(page.getByText("Off", { exact: true })).toBeVisible();
    await announce(page, "first_upload");
    await announce(page, "first_fix_logged");
    await expect(page.getByTestId("ease-survey")).toHaveCount(0);
    expect(await page.evaluate(() => window.localStorage.getItem("cl.funnel.events"))).toBeNull();
    expect(await page.evaluate(() => window.localStorage.getItem("cl.funnel.ease"))).toBeNull();

    await page.reload();
    await expect(page.getByRole("switch", { name: "Record product analytics" })).not.toBeChecked();
    await page.getByRole("switch", { name: "Record product analytics" }).check();
    await announce(page, "first_fix_logged");
    await expect(page.getByTestId("ease-survey")).toBeVisible();
    expect(await page.evaluate(() => window.localStorage.getItem("cl.funnel.events"))).toContain("first_fix_logged");
  });
});
