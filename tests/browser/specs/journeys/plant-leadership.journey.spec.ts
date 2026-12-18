import { expect, test } from "@playwright/test";
import { WIDTHS, runJourney } from "../../journeys/journey";

/**
 * Brief 266, Plant leadership (docs/departments.md): the plant scorecard leads to a line's story, the plant page shows
 * which departments are at risk and opens one, and the goals list agrees with what the department page says.
 */
for (const size of WIDTHS) {
  test(`plant leadership: scorecard, departments at risk, goals @ ${size.width}`, async ({ page }, info) => {
    await runJourney(page, info, "Plant leadership department", size)(async (j) => {
      await j.as({ persona: "manager", home_line_id: "line-a1" });
      const main = page.getByRole("main").first();

      await j.step("The scorecard opens a line's story", async () => {
        await j.start("/");
        await expect(page.getByRole("heading", { name: "Plant scorecard" })).toBeVisible();
        await j.go(main.getByRole("link", { name: /^Filler line 1/ }), /\/lines\/line-a1\/story$/, async () => {
          await expect(page.getByRole("heading", { level: 1, name: /Filler line 1: line story/ })).toBeVisible();
        });
      });

      await j.step("The plant page names the departments at risk; open one", async () => {
        await j.go(await j.sidebar(/^Plant$/), /\/plant\/plant-akron$/);
        await expect(page.getByRole("heading", { name: "Departments at risk" })).toBeVisible();
        await j.go(main.getByRole("link", { name: "Maintenance and reliability" }).first(), /\/departments\/dept-maintenance/, async () => {
          await expect(page.getByRole("heading", { level: 1, name: "Maintenance and reliability" })).toBeVisible();
        });
      });

      await j.step("The goals list shows what is at risk, and the department page has its own goal", async () => {
        await j.go(await j.sidebar(/^Goals/), /\/goals$/);
        const row = main.getByRole("button", { name: /Maintenance: Recover downtime minutes/ });
        await j.next(row, "the Maintenance goal");
        await expect(row).toContainText("At risk");
        await expect(row).toContainText("600 min to 520 min by 2027-03-31");
        await j.go(await j.sidebar(/^Departments/), /\/departments$/);
        await j.go(main.getByRole("link", { name: "Maintenance and reliability" }), /\/departments\/dept-maintenance/, async () => {
          const goals = page.getByRole("heading", { name: "Department goals" });
          await expect(goals).toBeVisible();
          await expect(main.getByText("Cut MTTR to 40 minutes")).toBeVisible();
        });
      });
    });
  });
}
