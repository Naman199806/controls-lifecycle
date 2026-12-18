import { expect, test } from "@playwright/test";
import { WIDTHS, runJourney } from "../../journeys/journey";

/**
 * Brief 266, Production (docs/departments.md): an operator round finds a problem and raises a ticket, a stop gets its
 * reason on the floor app, and a changeover is started and shows in the line's log. Rounds, tickets, stop reasons and
 * changeovers.
 */
const TOKEN = "journey-label-token-0001";

for (const size of WIDTHS) {
  test(`production: round, stop reason, changeover @ ${size.width}`, async ({ page }, info) => {
    await runJourney(page, info, "Production department", size)(async (j) => {
      await j.as({ persona: "engineer", home_line_id: "line-a1" });
      // The cap press has a printed label, as the sample floor app keeps it.
      await page.addInitScript((token) => {
        if (window.sessionStorage.getItem("cl.journey.label")) return;
        window.sessionStorage.setItem("cl.journey.label", "1");
        window.localStorage.setItem("cl.mock-floor.v1", JSON.stringify({
          tags: [{ id: "tag-1", machine_id: "mach-press", machine_name: "Cap press", line_id: "line-a1", token, printed_at: null, revoked: false, revoked_at: null, created_at: new Date().toISOString() }], logs: [],
        }));
      }, TOKEN);
      const main = page.getByRole("main").first();

      await j.step("An operator round finds a problem and raises a ticket", async () => {
        await j.start("/");
        await j.go(await j.sidebar(/^Operator rounds/), /\/lines\/line-a1\/rounds$/);
        await j.go(main.getByRole("link", { name: "Do a round on the phone" }), /\/floor\/rounds$/);
        await page.getByRole("button", { name: "Start Filler line daily care" }).click();
        await page.getByRole("textbox", { name: "Label code" }).fill(TOKEN);
        await page.getByRole("button", { name: "Open", exact: true }).click();
        const checks = page.getByTestId("checkpoint");
        await expect(checks).toHaveCount(3);
        await checks.nth(0).getByRole("button", { name: "OK", exact: true }).click();
        await checks.nth(1).getByRole("textbox", { name: /Reading/ }).fill("4,9");
        await expect(checks.nth(1)).toContainText("Not normal");
        await checks.nth(2).getByRole("button", { name: "Full" }).click();
        await page.getByRole("textbox", { name: "Your name" }).fill("Sam Operator");
        await page.getByRole("textbox", { name: "What is wrong" }).fill("Regulator drifting");
        await page.getByRole("button", { name: "Finish and raise 1 ticket" }).click();
        await expect(page.getByTestId("round-saved")).toBeVisible();
        await j.go(page.getByTestId("round-saved").getByRole("link", { name: /Ticket \d+/ }), /\/tickets\//, async () => {
          await expect(page.getByText("Cap press: Air pressure (4.9 bar)").first()).toBeVisible();
        });
      });

      await j.step("A stop is logged in two taps and is on the line's work", async () => {
        await j.go(await j.sidebar(/^My lines/), /\/my-lines$/);
        await j.go(page.getByRole("link", { name: /Filler line 1/ }).first(), /\/(my-)?lines\/line-a1$/);
        await page.getByRole("button", { name: "Capture", exact: true }).click();
        await page.getByRole("dialog", { name: "Capture" }).getByRole("button", { name: /^Stop/ }).click();
        await page.getByRole("button", { name: "Save stop" }).click();
        const toast = page.getByTestId("capture-toast");
        await expect(toast).toContainText(/Stop logged on /);
        await j.go(toast.getByRole("link", { name: "Add detail" }), /\/tickets\//, async () => {
          await expect(page.getByRole("heading", { level: 1 })).toContainText("Stop");
        });
      });

      await j.step("A changeover is started and is in the line's log", async () => {
        await j.go(await j.sidebar(/^Changeovers/), /\/lines\/line-a1\/changeovers$/);
        await j.go(main.getByRole("link", { name: "Run a changeover on the floor" }), /\/floor\/changeover\?l=line-a1$/);
        await page.getByRole("combobox", { name: "From product" }).fill("500 ml");
        await page.getByRole("combobox", { name: "To product" }).fill("1 L");
        await page.getByRole("button", { name: "Start changeover", exact: true }).click();
        await expect(page.getByText("0 of 5 steps done")).toBeVisible();
        for (let i = 5; i > 0; i--) await page.getByRole("button", { name: /Tap when done/ }).first().click();
        await page.getByRole("button", { name: /^Finish changeover/ }).click();
        await j.go(page.getByRole("link", { name: "Changeover log" }), /\/lines\/line-a1\/changeovers/, async () => {
          await expect(page.getByRole("heading", { level: 1, name: "Changeovers" })).toBeVisible();
          await expect(page.getByText("500 ml → 1 L").first()).toBeVisible();
        });
      });
    });
  });
}
