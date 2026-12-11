import { expect, test } from "@playwright/test";
import { join } from "node:path";
import { WIDTHS, runJourney } from "../../journeys/journey";

/**
 * Journey 4, a new plant admin on day one (docs/journeys.md): sign in, add a line, upload a messy work-order export,
 * see the day-one report, invite a tech. The export is synthetic (journeys/fixtures/messy-work-orders.csv): title
 * rows, a blank row, mixed dates and units, machine names typed several ways, a TOTAL row.
 */
const MESSY = join(__dirname, "..", "..", "journeys", "fixtures", "messy-work-orders.csv");

for (const size of WIDTHS) {
  test(`new plant admin, day one @ ${size.width}`, async ({ page }, info) => {
    await runJourney(page, info, "New plant admin, day one", size)(async (j) => {
      const main = page.getByRole("main");
      const lineName = `Bottling line ${size.width}`;

      await j.step("Sign in", async () => {
        await j.start("/login");
        await expect(main.getByText("Demo mode: no sign-in needed")).toBeVisible();
        await j.go(main.getByRole("link", { name: "Enter demo" }), /\/plants$/);
      });

      await j.step("Open the new site", async () => {
        await j.go(main.getByRole("link", { name: "Toledo (new site)" }).first(), /\/plants\/plant-toledo$/, async () => {
          await expect(page.getByRole("heading", { level: 1, name: "Toledo (new site)" })).toBeVisible();
        });
      });

      await j.step("Add a line", async () => {
        const name = main.locator("form").filter({ has: page.getByRole("button", { name: "Add line" }) }).getByLabel("Name");
        await j.next(name, "the new line's name", j.phone ? "On a phone the Add line form sits under the machines table." : undefined);
        await name.fill(lineName);
        await main.getByRole("button", { name: "Add line" }).click();
        await expect(main.getByRole("link", { name: new RegExp(lineName) }).first()).toBeVisible();
        await j.shoot("line-added");
      });

      await j.step("Open the new line and its onboarding", async () => {
        await j.go(main.getByRole("link", { name: new RegExp(lineName) }).first(), /\/lines\/[^/]+$/, async () => {
          await expect(page.getByRole("heading", { level: 1, name: lineName })).toBeVisible();
        });
        await j.go(main.getByRole("link", { name: "Onboard this line" }), /\/onboard\?line=/, undefined,
          "The line overview puts \"Onboard this line\" below the cockpit; a new, empty line has nothing else to do first.");
      });

      await j.step("Upload a messy work-order export", async () => {
        const report = main.getByRole("button", { name: /Build the day-one report/ });
        await j.next(report, "Build the day-one report", "The day-one report card is third on the onboarding page, under the cost and the five file cards.");
        await page.locator("#d1-wo").setInputFiles(MESSY);
        await report.click();
      });

      await j.step("See the day-one report", async () => {
        await expect(main.getByText(/Top repeat faults|Machine names to check|What more data would add/).filter({ visible: true }).first()).toBeVisible();
        await j.shoot("day-one");
      });
      j.open("Day-one report reads the file", "Offline, the day-one report is the sample report whatever the file says (features/onboarding/day-one-demo.ts); only the API reads the export.");

      await j.step("Invite a tech", async () => {
        if (j.phone) await page.getByRole("button", { name: /^(Open menu|Menu|More)$/ }).first().click();
        // Brief 162: Settings sits in the Admin section, which starts shut unless the person is a known admin.
        const admin = page.getByRole("navigation", { name: "Primary" }).getByRole("button", { name: /^Admin/ });
        if ((await admin.getAttribute("aria-expanded")) === "false") await admin.click();
        await j.go(page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Settings" }), /\/settings\/team$/);
        await main.getByLabel("Email").fill("night.tech@example.com");
        const send = main.getByRole("button", { name: "Send invite" });
        await j.next(send);
        await send.click();
        await expect(main.getByText("night.tech@example.com").filter({ visible: true }).first()).toBeVisible();
        await j.shoot("invite");
      });
    });
  });
}
