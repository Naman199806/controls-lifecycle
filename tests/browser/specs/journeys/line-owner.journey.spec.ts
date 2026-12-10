import { expect, test } from "@playwright/test";
import { WIDTHS, runJourney } from "../../journeys/journey";
import { minutesIn } from "../../journeys/numbers";

/**
 * Journey 1, the line owner's morning (docs/journeys.md): open Home, see the last 24 hours and the week, open the
 * biggest loss, see what is being done about it, open the results, export the one-page summary.
 */
const FAR_ONBOARD = "On a phone the line overview puts \"Onboard this line\" below the cockpit. Left open: brief 141 puts Results in the sidebar.";

for (const size of WIDTHS) {
  test(`line owner's morning @ ${size.width}`, async ({ page }, info) => {
    await runJourney(page, info, "Line owner's morning", size)(async (j) => {
      await j.as({ persona: "engineer", home_line_id: "line-a1" });
      const main = page.getByRole("main");
      const cockpit = main.getByRole("region", { name: "Line cockpit" });

      await j.step("Open Home: the last 24 hours and the week", async () => {
        await j.start("/");
        await expect(page.getByRole("heading", { level: 1, name: "Home · Filler line 1" })).toBeVisible();
        const health = cockpit.getByRole("region", { name: "Line health" });
        const stat = (label: string) => health.getByText(label, { exact: true }).locator("..");
        await j.next(stat("OEE today"), "OEE today (last 24 hours)");
        j.remember("OEE this week", (await stat("OEE this week").innerText()).match(/\d+(\.\d)?%/)?.[0] ?? "", "Home");
        j.remember("OEE today", (await stat("OEE today").innerText()).match(/\d+(\.\d)?%/)?.[0] ?? "", "Home");
        await j.shoot("home");
      });

      const losses = cockpit.getByRole("region", { name: "Top losses this week" });
      const top = losses.getByRole("listitem").first();
      await j.step("See the biggest loss of the week", async () => {
        await expect(top).toBeVisible();
        const label = (await top.getByRole("link", { name: /^1\. / }).innerText()).replace(/^1\.\s*/, "");
        j.remember("Biggest loss", label, "Home");
        j.remember("Biggest loss minutes", String(minutesIn(await top.innerText())), "Home");
      });

      await j.step("Open the biggest loss: the machine's downtime by reason", async () => {
        await j.go(top.getByRole("link", { name: /^1\. / }), /\/machines\/mach-press\/performance$/, async () => {
          await expect(page.getByRole("heading", { level: 1, name: "OEE & downtime" })).toBeVisible();
        });
        await j.next(main.getByText(/CAPJAM · Cap jam/), "the Cap jam row");
        const after = (await main.innerText()).split(/CAPJAM · Cap jam/)[1] ?? "";
        j.remember("Biggest loss minutes", String(minutesIn(after.split("\n").find((l) => /min|h/.test(l)) ?? "")), "the machine's Performance page");
      });

      await j.step("See what is being done: the line story", async () => {
        await j.go(page.getByRole("navigation", { name: "Breadcrumb" }).getByRole("link", { name: "Filler line 1" }), /\/lines\/line-a1$/);
        await j.go(page.getByRole("navigation", { name: "Line sections" }).getByRole("link", { name: "Improve" }), /\/lines\/line-a1\/kpis$/);
        await j.go(page.getByRole("navigation", { name: "Improve pages" }).getByRole("link", { name: "Line story" }), /\/lines\/line-a1\/story$/);
        await expect(page.getByRole("heading", { level: 1, name: /line story/ })).toBeVisible();
        const doing = main.getByRole("region", { name: "What we are doing" });
        await j.next(doing.getByRole("listitem").first(), "What we are doing");
        const week = main.getByText("OEE this week", { exact: true }).filter({ visible: true }).first().locator("..");
        j.remember("OEE this week", (await week.innerText()).match(/\d+(\.\d)?%/)?.[0] ?? "", "the line story");
        const why = await main.getByRole("region", { name: "Why" }).innerText();
        j.remember("Biggest loss", why.match(/biggest loss was “([^”]+)”/)?.[1] ?? "", "the line story");
        j.remember("Biggest loss minutes", why.match(/biggest loss was “[^”]+”: (\d+) min/)?.[1] ?? "", "the line story");
        await j.shoot("line-story");
      });

      j.open("Open Results", "No Results page on main: brief 141 (pilot focus) adds it. Until then the pilot results are under Line › Onboard this line › Pilot tracker.");

      await j.step("Open the pilot results (stand-in for Results)", async () => {
        await j.go(page.getByRole("navigation", { name: "Line sections" }).getByRole("link", { name: "Overview" }), /\/lines\/line-a1$/);
        await j.go(main.getByRole("link", { name: "Onboard this line" }), /\/onboard\?line=line-a1$/, undefined, FAR_ONBOARD);
        // A jump within the page: the checklist chip scrolls to the tracker.
        const chip = main.getByRole("list", { name: "Checklist" }).getByRole("link", { name: /Pilot tracker/ });
        await j.next(chip, "the Pilot tracker chip");
        await chip.click();
        await expect(page).toHaveURL(/#pilot-step-tracker$/);
        await j.next(main.getByRole("heading", { name: "5. Pilot tracker" }), "the pilot tracker");
      });

      await j.step("Export the one-page summary", async () => {
        const button = main.getByRole("button", { name: "Download pilot report" });
        await j.next(button);
        await button.click();
        // Offline there is no server to build the PDF: the app says so instead of doing nothing.
        await expect(main.getByText(/Sample data: .*Connect the app to download it\./)).toBeVisible();
      });
      j.open("One-page summary matches Home", "The pilot sample (features/onboarding/pilot-demo.ts) is another synthetic line (Akron bottling, Filler / Capper, $25K an hour): its downtime and cost do not match Home ($12,000 an hour) or the line story.");
    });
  });
}
