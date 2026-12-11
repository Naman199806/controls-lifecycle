import { expect, test } from "@playwright/test";
import { WIDTHS, runJourney } from "../../journeys/journey";

/**
 * Journey 2, the tech at 2 a.m. on a phone (docs/journeys.md): a stop alert arrives, open it, troubleshoot the fault
 * code, check the cited manual page, find the spare and its bin, log the fix, confirm or reject the answer.
 * Runs at 390 (the story) and at 1440 (the same tech at the maintenance desk).
 */
for (const size of WIDTHS) {
  test(`tech at 2 a.m. @ ${size.width}`, async ({ page }, info) => {
    await runJourney(page, info, "Tech at 2 a.m.", size)(async (j) => {
      await j.as({ persona: "maintenance", home_line_id: "line-a1" });
      const main = page.getByRole("main");
      const answer = main.locator(".scroll-mt-4").filter({ has: page.getByText("Was this answer right?") });

      await j.step("A stop alert arrives: open My alerts from the notification", async () => {
        await j.start("/me/alerts");
        await expect(page.getByRole("heading", { level: 1, name: "My alerts" })).toBeVisible();
        await j.next(main.getByText("No response: Filler line 1 was down 40 min"), "the stop alert");
        await expect(main.getByText(/Cap press stopped on E-415/)).toBeVisible();
        await j.shoot("alert");
      });

      await j.step("Open the alert: troubleshoot opens on the fault code", async () => {
        const open = main.getByRole("link", { name: "Open" }).first();
        await expect(open).toHaveAttribute("href", "/machines/mach-press/troubleshoot?code=E-415");
        await j.go(open, /\/machines\/mach-press\/troubleshoot\?code=E-415$/, async () => {
          await expect(page.getByLabel("Fault code on the screen")).toHaveValue("E-415");
        });
      });

      await j.step("Troubleshoot the fault code: a cited answer", async () => {
        // exact: the "More · Ask / fault code" tab is also a button with "Ask" in its name.
        const ask = main.getByRole("button", { name: "Ask", exact: true });
        await j.next(ask, "Ask");
        await ask.click();
        await expect(answer.getByText("WO-1142").filter({ visible: true }).first()).toBeVisible();
        await expect(answer.getByText("CP-200 manual.pdf p.14").filter({ visible: true }).first()).toBeVisible();
        await j.shoot("answer");
      });

      await j.step("Check the cited manual page", async () => {
        const cited = answer.getByRole("link", { name: "Open page" }).filter({ visible: true });
        const p14 = answer.locator('a[href*="page=14"]').first();
        await expect(cited.first()).toBeVisible();
        // The tech taps the citation marker "1" next to the fault-table line; the answer jumps to its sources.
        const marker = answer.locator('a[href="#src-1"]').first();
        await j.next(marker, "citation marker 1");
        await marker.click();
        await j.go(p14, /\/machines\/mach-press\/manuals\?(doc|document)=doc-manual-cp200&page=14$/, async () => {
          const viewer = page.getByRole("dialog").filter({ hasText: /Page 14/ });
          await expect(viewer).toBeVisible();
          await expect(viewer).toContainText("E-415   Cap jam: spindle torque high");
        }, j.phone ? "On a phone the citation list sits under the whole answer (safety, causes, steps, parts, last time)." : undefined);
        await j.shoot("manual-page");
        // Close the page, then Back. (Back without closing, after a Forward, leaves the drawer over the answer: open break.)
        await page.getByRole("button", { name: "Close page" }).click();
        await page.goBack();
        await expect(page, "Back returns to the answer").toHaveURL(/troubleshoot\?code=E-415$/);
        await expect(answer.getByText("Was this answer right?"), "Back keeps the answer").toBeVisible();
      });

      j.open("Back after Forward on a cited manual page", "Back, Forward, Back from the manual page leaves its page drawer over the troubleshoot answer (Next keeps the hidden route's fixed drawer on screen). Closing the drawer first avoids it.");

      await j.step("Find the spare and its bin", async () => {
        const part = answer.getByText("22F-D013N104", { exact: true }).filter({ visible: true }).first();
        await j.next(part, "the part the fix needs");
        const shelf = (await answer.getByText(/On the shelf:/).filter({ visible: true }).first().innerText());
        j.remember("22F-D013N104 on the shelf (this plant)", /None in stock/.test(shelf) ? "0" : shelf.match(/\d+/)?.[0] ?? "", "the answer");
        await j.go(answer.getByRole("link", { name: "See spares" }).first(), /\/spares\?plant=plant-akron&catalog=22F-D013N104$/, async () => {
          await expect(main.getByText("22F-D013N104").filter({ visible: true }).first()).toBeVisible();
        });
        const row = main.getByText("ON THE SHELF", { exact: true }).or(main.getByText("On the shelf", { exact: true })).first().locator("..");
        j.remember("22F-D013N104 on the shelf (this plant)", (await row.innerText()).match(/\d+/)?.[0] ?? "", "the spares page");
        await expect(main.getByText(/1 at Toledo \(new site\)/).filter({ visible: true }).first(), "where the nearest spare is").toBeVisible();
        await page.goBack();
      });
      j.open("The spare's bin", "The stock chip on 22F-D013N104 says \"1 on shelf · T-4\" while the row says 0 on the shelf here: the chip counts Toledo's bin T-4 without naming the plant (components/parts, not fixed here).");

      await j.step("Log the fix on an incident", async () => {
        await j.go(main.getByRole("link", { name: "Open incident" }).first(), /\/incidents\/new\?machine=mach-press&code=E-415/, async () => {
          await expect(page.getByRole("heading", { level: 1, name: "New incident" })).toBeVisible();
        });
        const create = main.getByRole("button", { name: "Open incident" });
        await j.next(create, "Open incident");
        await create.click();
        await expect(page).toHaveURL(/\/incidents\/inc-/);
        await main.getByRole("button", { name: "Worked" }).first().click();
        await main.getByRole("textbox", { name: "What", exact: true }).filter({ visible: true }).first().fill("Replaced worn chuck inserts; torque back to 2.3 N·m");
        const log = main.getByRole("button", { name: "Log worked" });
        await j.next(log);
        await log.click();
        await expect(main.getByText("Replaced worn chuck inserts; torque back to 2.3 N·m").filter({ visible: true }).first()).toBeVisible();
        await j.shoot("logged");
      });

      await j.step("Confirm or reject the answer", async () => {
        await page.goBack();                                        // the new-incident form
        await page.goBack();                                        // the answer
        await expect(page).toHaveURL(/\/machines\/mach-press\/troubleshoot\?code=E-415$/);
        if (!(await answer.count())) await main.getByRole("button", { name: "Ask", exact: true }).click();
        const right = answer.getByRole("button", { name: "Right", exact: true });
        await j.next(right, "Was this answer right?", "\"Was this answer right?\" is at the very end of a long answer (sources and citation checks come first), at every width.");
        await right.click();
        await expect(answer.getByText("Thanks. Marked right; it counts toward this line's accuracy.")).toBeVisible();
      });
    });
  });
}
