import { expect, test } from "@playwright/test";
import { WIDTHS, runJourney } from "../../journeys/journey";

/**
 * Brief 266, Quality (docs/departments.md): a hold in the Quality queue, the rework it needs, and a controlled
 * line-book change that is proposed, approved by every required team and published. Tickets, then the line book.
 */
for (const size of WIDTHS) {
  test(`quality: hold, rework, controlled line-book change @ ${size.width}`, async ({ page }, info) => {
    await runJourney(page, info, "Quality department", size)(async (j) => {
      await j.as({ persona: "quality", home_line_id: "line-a1" });
      const main = page.getByRole("main").first();
      const actAs = async (name: string) => { await page.getByLabel("Act as").first().selectOption({ label: name }); };

      await j.step("The Quality queue shows the hold; open it", async () => {
        await j.start("/");
        await expect(page.getByRole("heading", { level: 1, name: "Quality queue" })).toBeVisible();
        await j.go(main.getByRole("link", { name: /^#1009 Label misprint on lot 2231/ }), /\/tickets\/seed-9$/, async () => {
          await expect(page.getByRole("heading", { level: 1 })).toContainText("hold the pallets");
        });
      });

      await j.step("The hold needs rework: a rework ticket is made", async () => {
        await j.go(await j.sidebar(/^Tickets/), /\/tickets$/);
        await j.go(main.getByRole("link", { name: "New ticket" }), /\/tickets\/new/);
        await main.getByLabel("Title").fill("Rework 24 cases of lot 2231");
        await main.getByRole("combobox", { name: "Kind", exact: true }).selectOption({ label: "Rework" });
        await main.getByRole("button", { name: "Create ticket" }).click();
        await expect(page.getByRole("heading", { level: 1 })).toContainText("Rework 24 cases of lot 2231");
        await expect(page.getByText("Rework", { exact: true }).first()).toBeVisible();
      });

      await j.step("A controlled setting is proposed on the line book", async () => {
        await j.go(await j.sidebar(/^Line book/), /\/book/);
        await j.go(main.getByRole("link", { name: "Filler line 1 line book" }).first(), /\/book\/[a-z0-9]+$/);
        const settings = page.getByRole("region", { name: /Machine settings and setpoints/ });
        await expect(settings).toContainText("Controlled");
        await settings.getByRole("button", { name: "Propose a change" }).click();
        const form = page.getByRole("form", { name: "Propose a change" });
        await form.getByRole("textbox", { name: "Value, row 2" }).fill("13");
        await expect(form.getByRole("table").getByText("13")).toBeVisible();
        await form.getByLabel("Reason").fill("Closure supplier changed; torque window moved up");
        await form.getByRole("button", { name: "Send for approval" }).click();
        await expect(page.getByText("You asked for this change")).toBeVisible();
      });

      await j.step("Controls, Quality and Production approve; it is published", async () => {
        // The demo has no sign-in: pick the person for each team, and wait for the approval to show before the next.
        const approve = async (who: string, team: string, nth: number) => {
          await actAs(who);
          const button = page.getByRole("button", { name: `Approve for ${team}` });
          await expect(button).toBeVisible();
          await button.click();
          await expect(page.getByText("Approved", { exact: true })).toHaveCount(nth);
        };
        await approve("Dev Patel", "Controls", 1);
        await approve("Lena Fischer", "Quality", 2);
        await actAs("Tom Hughes");
        await page.getByRole("button", { name: "Approve for Production" }).click();
        await expect(page.getByText("Published as version 2").first()).toBeVisible();
      });
    });
  });
}
