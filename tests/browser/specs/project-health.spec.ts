import { expect, test } from "@playwright/test";

/**
 * Brief 238 (mock mode): health from facts on the project list, a department template with its phases and PPAP
 * checklist, the weekly update drafted from facts and posted by a person, and closing only with a result or a reason.
 */
test.describe("projects that report themselves", () => {
  test("health badges say why", async ({ page }) => {
    await page.goto("/lines/line-a1/projects");
    const row = page.getByRole("table", { name: "Projects" }).getByRole("row", { name: /Guard door fixture/ });
    await expect(row.getByTestId("health-badge")).toContainText("Off track");
    await expect(row.getByTestId("health-badge")).toContainText("Due date passed");
  });

  test("an APQP template project, its weekly update and a close-out with a reason", async ({ page }) => {
    await page.goto("/lines/line-a1/projects");
    await page.getByLabel("Title", { exact: true }).fill("Cap launch 2027");
    await page.getByRole("textbox", { name: "Owner", exact: true }).fill("Erin Walsh");
    await page.getByLabel("Start from").selectOption({ label: "APQP launch with PPAP" });
    await page.getByLabel("Start date").fill("2027-01-04");
    await page.getByLabel("Due date", { exact: true }).fill("2027-06-30");
    await page.getByRole("button", { name: "Create project" }).click();
    const table = page.getByRole("table", { name: "Projects" });
    await expect(table.getByRole("row", { name: /Cap launch 2027/ }).getByTestId("health-badge")).toContainText("On track");
    await table.getByRole("link", { name: "Cap launch 2027" }).click();

    await expect(page.getByRole("region", { name: "Health from facts" })).toContainText("no milestone is late");
    await expect(page.getByRole("list", { name: "Milestones timeline" })).toContainText("Product and process validation");
    const draft = page.getByLabel("Weekly update text");
    await expect(draft).toHaveValue(/Next milestone: Plan and define/);
    await draft.fill("Tooling order placed. On plan.");
    await page.getByRole("button", { name: "Post weekly update" }).click();
    await expect(page.getByRole("list", { name: "Owner posts" })).toContainText("Tooling order placed.");

    await page.getByRole("tab", { name: "Table" }).click();
    await expect(page.getByLabel("Title of PPAP 18: Part submission warrant").filter({ visible: true }).first()).toHaveValue("PPAP 18: Part submission warrant");
    await page.getByRole("tab", { name: "Home" }).click();

    await page.getByRole("button", { name: "Mark done and check the result" }).click();
    await page.getByLabel("No result reason").fill("A launch: there is no earlier loss to measure against.");
    await page.getByRole("button", { name: "Close with no measurable result" }).click();
    await expect(page.getByRole("list", { name: "Update history" })).toContainText("No measurable result:");
  });
});
