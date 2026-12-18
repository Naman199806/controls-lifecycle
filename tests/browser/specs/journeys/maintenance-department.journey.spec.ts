import { expect, test } from "@playwright/test";
import { WIDTHS, runJourney } from "../../journeys/journey";

/**
 * Brief 266, Maintenance and reliability (docs/departments.md): a stop alert becomes a work order, the work order is
 * closed as fixed with the fix written down, and the next person finds that fix on the machine. Three tasks across
 * alerts, troubleshooting, tickets and fault history.
 */
for (const size of WIDTHS) {
  test(`maintenance: alert, work order, fix on record @ ${size.width}`, async ({ page }, info) => {
    await runJourney(page, info, "Maintenance department", size)(async (j) => {
      await j.as({ persona: "maintenance", home_line_id: "line-a1" });
      const main = page.getByRole("main").first();

      await j.step("An alert opens on the fault it is about", async () => {
        await j.start("/me/alerts");
        await expect(page.getByRole("heading", { level: 1, name: "My alerts" })).toBeVisible();
        await expect(main.getByText(/Cap press stopped on E-415/)).toBeVisible();
        await j.go(main.getByRole("link", { name: "Open" }).first(), /\/machines\/mach-press\/troubleshoot\?code=E-415$/, async () => {
          await expect(page.getByLabel("Fault code on the screen")).toHaveValue("E-415");
        });
      });

      await j.step("The alert becomes a work order, with its fault code", async () => {
        await j.go(main.getByRole("link", { name: "Create work order" }), /\/tickets\/new\?kind=work_order&machine=mach-press&from=fault&fault=E-415/);
        await expect(main.getByLabel("Title")).toHaveValue(/E-415 on Cap press/);
        await main.getByRole("button", { name: "Create ticket" }).click();
        await expect(page.getByRole("heading", { level: 1 })).toContainText("Fault E-415 on Cap press");
      });

      await j.step("Close it as fixed and write down the fix", async () => {
        await page.getByLabel("Close as").selectOption({ label: "Fixed" });
        const card = page.getByTestId("close-with-fix").filter({ visible: true });
        await j.next(card, "the fix card");
        await card.getByLabel(/^What fixed it/).fill("Replaced the spindle torque sensor");
        await card.getByLabel(/^Parts used/).fill("Torque sensor");
        await card.getByLabel(/^Minutes to fix/).fill("35");
        const name = card.getByLabel(/name/i);
        if (await name.count()) await name.first().fill("Ana");
        await card.getByRole("button", { name: "Save the fix" }).click();
        await expect(card).toContainText("Replaced the spindle torque sensor");
        await expect(card).toContainText("Torque sensor · 35 min");
      });

      await j.step("Fault history opens the machines, each with its last fixes", async () => {
        await j.go(await j.sidebar(/^Fault history/), /\/machines$/);
        await j.go(main.getByRole("link", { name: /Cap press/ }).first(), /\/machines\/mach-press$/, async () => {
          await expect(page.getByTestId("last-time-panel").filter({ visible: true })).toBeVisible();
        });
      });

      await j.step("The fault comes back: the new work order shows last time's fix", async () => {
        await j.go(await j.sidebar(/^My alerts/), /\/me\/alerts$/);
        await j.go(main.getByRole("link", { name: "Open" }).first(), /troubleshoot\?code=E-415$/);
        await j.go(main.getByRole("link", { name: "Create work order" }), /\/tickets\/new\?/);
        await main.getByRole("button", { name: "Create ticket" }).click();
        const fixes = page.getByTestId("last-time-panel").filter({ visible: true }).getByTestId("last-time-fix");
        await j.next(fixes.first(), "last time's fix");
        await expect(fixes.first()).toContainText("Replaced the spindle torque sensor");
        await expect(fixes.first()).toContainText("Same machine, same fault code E-415");
      });
    });
  });
}
