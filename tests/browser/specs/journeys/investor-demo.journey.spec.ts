import { expect, test } from "@playwright/test";
import { WIDTHS, runJourney } from "../../journeys/journey";

/**
 * Journey 5, the investor demo (docs/journeys.md): take the tour start to finish, then reset the demo.
 * The tour's own content is checked step by step in specs/tour.demo.spec.ts; this walks it as an investor would.
 */
for (const size of WIDTHS) {
  test(`investor demo @ ${size.width}`, async ({ page }, info) => {
    await runJourney(page, info, "Investor demo", size)(async (j) => {
      const card = page.getByRole("dialog").filter({ has: page.getByText(/^Step \d+ of \d+$/) });

      await j.step("Open the app and start the tour", async () => {
        await j.start("/");
        if (j.phone) await page.getByRole("button", { name: /^(Open menu|Menu|More)$/ }).first().click();
        const take = page.getByRole("button", { name: "Take the tour" }).filter({ visible: true }).first();
        await j.next(take, "Take the tour");
        await take.click();
        await expect(card.getByText(/^Step 1 of \d+$/)).toBeVisible();
        await j.shoot("tour-start");
      });

      let total = 0;
      await j.step("Take the tour start to finish", async () => {
        total = Number(((await card.getByText(/^Step 1 of \d+$/).textContent()) ?? "").match(/of (\d+)/)?.[1]);
        expect(total).toBeGreaterThan(3);
        for (let n = 1; n < total; n++) {
          await expect(card.getByText(`Step ${n} of ${total}`, { exact: true })).toBeVisible();
          const next = card.getByRole("button", { name: "Next" });
          await j.next(next, `Next on step ${n}`);
          await next.click();
        }
        await expect(card.getByText(`Step ${total} of ${total}`, { exact: true })).toBeVisible();
        await expect(card.getByRole("button", { name: "Finish" })).toBeVisible();
        await j.shoot("tour-end");
      });

      await j.step("Reset the demo", async () => {
        const reset = card.getByRole("button", { name: "Reset demo" });
        await j.next(reset, "Reset demo");
        await reset.click();
        await expect(page).toHaveURL(/\/$/);
        await expect(card).toHaveCount(0);
        await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      });
      j.open("Reset after Finish", "\"Reset demo\" lives only on the tour card: after Finish the only way back to it is to start the tour again.");
    });
  });
}
