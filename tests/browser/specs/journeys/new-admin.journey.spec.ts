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
        // Since brief 196 "Add line" opens the step-by-step wizard instead of a one-field form.
        await j.go(main.getByRole("link", { name: "Add line" }), /\/lines\/new\?plant=/, undefined, undefined, async () => {
          await expect(page.getByRole("heading", { level: 1, name: "Toledo (new site)" })).toBeVisible();
        });
        const name = main.getByLabel("Line name");
        await j.next(name, "the new line's name");
        await name.fill(lineName);
        await main.getByRole("button", { name: "Create the line and start" }).click();
        await expect(page.getByRole("heading", { level: 1, name: `Set up ${lineName}` })).toBeVisible();
        await j.shoot("line-added");
        await page.goBack(); await page.goBack(); // back to the plant page, where the new line is listed
        await expect(page).toHaveURL(/\/plants\/plant-toledo$/);
      });

      await j.step("Open the new line and its onboarding", async () => {
        await j.go(main.getByRole("link", { name: new RegExp(lineName) }).first(), /\/lines\/[^/]+$/, async () => {
          await expect(page.getByRole("heading", { level: 1, name: lineName })).toBeVisible();
        });
        // Since brief 143 "Onboard this line" is in the line's "More actions" menu on Overview.
        const onboard = await j.fromMenu(main.getByRole("button", { name: "More actions" }), "Onboard this line");
        await j.go(onboard, /\/onboard\?line=/);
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
        await j.go(await j.sidebar("Settings"), /\/settings\/team$/);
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
