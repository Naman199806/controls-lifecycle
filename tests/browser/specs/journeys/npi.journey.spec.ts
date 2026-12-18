import { expect, test } from "@playwright/test";
import { WIDTHS, runJourney } from "../../journeys/journey";

/**
 * Brief 266, NPI / launch (docs/departments.md): the launch queue shows an issue past its SLA, a PPAP item is added
 * with a due date, and it is found in the ticket list.
 */
for (const size of WIDTHS) {
  test(`npi: launch issue, PPAP item, tickets @ ${size.width}`, async ({ page }, info) => {
    await runJourney(page, info, "NPI department", size)(async (j) => {
      await j.as({ persona: "engineer", home_line_id: "line-a1" });
      await page.addInitScript(() => {
        if (window.sessionStorage.getItem("cl.journey.viewer")) return;
        window.sessionStorage.setItem("cl.journey.viewer", "1");
        window.localStorage.setItem("rl.access.viewer", JSON.stringify({ department: "npi", level: "lead" }));
      });
      const rows = page.getByTestId("department-row").filter({ visible: true });

      await j.step("The launch queue shows an issue past its SLA", async () => {
        await j.start("/departments/npi/work");
        await expect(page.getByRole("heading", { level: 1, name: "NPI / launch" })).toBeVisible();
        await expect(rows.filter({ hasText: "Label skew" }).getByText("Past SLA ×2")).toBeVisible();
      });

      await j.step("A PPAP item is added with its due date", async () => {
        await page.getByRole("button", { name: "New: PPAP item" }).click();
        await page.getByLabel("PPAP element").fill("Control plan");
        await page.getByLabel("Due", { exact: true }).fill("2030-01-31");
        await page.getByRole("button", { name: "Send request" }).click();
        await expect(rows.filter({ hasText: "Control plan" })).toBeVisible();
      });

      await j.step("The PPAP item is a ticket anyone on the launch can find", async () => {
        await j.go(page.getByRole("main").first().getByRole("link", { name: "All tickets" }), /\/tickets$/);
        await expect(page.getByRole("link", { name: /Control plan/ }).first()).toBeVisible();
      });
    });
  });
}
