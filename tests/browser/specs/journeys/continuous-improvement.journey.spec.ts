import { expect, test } from "@playwright/test";
import { WIDTHS, runJourney } from "../../journeys/journey";

/**
 * Brief 266, Continuous improvement (docs/departments.md): an idea is sent in three taps from the floor, it is in the
 * ideas queue with its author, and the queue links on to all tickets.
 */
for (const size of WIDTHS) {
  test(`continuous improvement: idea, queue, tickets @ ${size.width}`, async ({ page }, info) => {
    await runJourney(page, info, "Continuous improvement department", size)(async (j) => {
      await j.as({ persona: "engineer", home_line_id: "line-a1" });
      await page.addInitScript(() => {
        if (window.sessionStorage.getItem("cl.journey.viewer")) return;
        window.sessionStorage.setItem("cl.journey.viewer", "1");
        window.localStorage.setItem("rl.access.viewer", JSON.stringify({ department: "continuous_improvement", level: "lead" }));
      });
      const main = page.getByRole("main").first();
      const rows = page.getByTestId("department-row").filter({ visible: true });

      await j.step("An idea is sent in three taps", async () => {
        await j.start("/departments/continuous_improvement/work/idea");
        await page.getByRole("button", { name: "Safety" }).click();
        await page.getByRole("button", { name: "Somewhere else" }).click();
        await page.getByRole("button", { name: "Send idea" }).click();
        await expect(page.getByText("Idea sent")).toBeVisible();
      });

      await j.step("The idea is in the queue with its author", async () => {
        await j.go(page.getByRole("link", { name: "See the ideas" }), /\/departments\/continuous_improvement\/work$/, async () => {
          await expect(page.getByRole("heading", { level: 1, name: "Continuous improvement" })).toBeVisible();
        });
        await expect(rows.filter({ hasText: "Safety idea" }).first()).toBeVisible();
      });

      await j.step("The queue leads on to all tickets", async () => {
        await j.go(main.getByRole("link", { name: "All tickets" }), /\/tickets$/);
        await expect(page.getByRole("heading", { level: 1, name: "Tickets" })).toBeVisible();
      });
    });
  });
}
