import { expect, test } from "@playwright/test";
import { WIDTHS, runJourney } from "../../journeys/journey";

/**
 * Brief 266, Process engineering (docs/departments.md): an engineering change is approved by Quality and Production,
 * a new change request cannot be approved by the person who asked for it, and the request is in the ticket list.
 */
for (const size of WIDTHS) {
  test(`process engineering: engineering change approval @ ${size.width}`, async ({ page }, info) => {
    await runJourney(page, info, "Process engineering department", size)(async (j) => {
      await j.as({ persona: "engineer", home_line_id: "line-a1" });
      await page.addInitScript(() => {
        if (window.sessionStorage.getItem("cl.journey.viewer")) return;
        window.sessionStorage.setItem("cl.journey.viewer", "1");
        window.localStorage.setItem("rl.access.viewer", JSON.stringify({ department: "process_engineering", level: "lead" }));
      });
      const main = page.getByRole("main").first();
      const rows = page.getByTestId("department-row").filter({ visible: true });
      const change = "Widen the reject chute";

      await j.step("The department queue lists an engineering change waiting for approval", async () => {
        await j.start("/departments/process_engineering/work");
        await expect(page.getByRole("heading", { level: 1, name: "Process engineering" })).toBeVisible();
        await expect(rows.filter({ hasText: "Add a guide rail" })).toBeVisible();
      });

      await j.step("Quality and Production approve it", async () => {
        const sample = rows.filter({ hasText: "Add a guide rail" });
        await sample.getByRole("button", { name: "Approve for Quality" }).click();
        await sample.getByRole("button", { name: "Approve for Production" }).click();
        await expect(sample.getByText("Approval: approved")).toBeVisible();
      });

      await j.step("A new change request cannot be approved by whoever asked for it", async () => {
        await page.getByRole("button", { name: "New: Engineering change request" }).click();
        await page.getByLabel("What changes").fill(change);
        await page.getByLabel("Why", { exact: true }).fill("Rejects jam");
        await page.getByLabel("Affected machines and SOPs").fill("Checkweigher");
        await page.getByRole("button", { name: "Send request" }).click();
        const mine = rows.filter({ hasText: change });
        await mine.getByRole("button", { name: "Approve for Quality" }).click();
        await expect(page.getByRole("alert").filter({ hasText: "another person decides it" })).toBeVisible();
        await expect(mine.getByText("Approval: pending")).toBeVisible();
      });

      await j.step("The request is in the ticket list", async () => {
        await j.go(main.getByRole("link", { name: "All tickets" }), /\/tickets$/);
        await expect(page.getByRole("link", { name: new RegExp(change) }).first()).toBeVisible();
      });
    });
  });
}
