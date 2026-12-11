import { expect, test } from "@playwright/test";
import { WIDTHS, runJourney } from "../../journeys/journey";
import { minutesIn } from "../../journeys/numbers";
import { RESULTS_HREF } from "../../../../apps/web/features/focus/items";

/**
 * Journey 1, the line owner's morning (docs/journeys.md): open Home, see the last 24 hours and the week, open the
 * biggest loss, see what is being done about it, open the results, export the one-page summary.
 */
const FAR_PLAN = "On a phone Settings lists its pages above the page itself; Plan (the pilot results) is 8th.";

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

      await j.step("Open Results: the pilot against its baseline", async () => {
        // Results is brief 141's RESULTS_HREF (the pilot under Settings › Plan). With pilot focus off (the demo's
        // default) the sidebar reaches it through Settings.
        await j.go(await j.sidebar("Settings"), /\/settings\/team$/);
        const plan = main.getByRole("navigation", { name: "Settings" }).getByRole("link", { name: /^Plan\b/ });
        await j.go(plan, new RegExp(`${RESULTS_HREF}$`), async () => {
          await expect(main.getByRole("heading", { level: 2, name: "Free pilot · Filler line 1" })).toBeVisible();
        }, j.phone ? FAR_PLAN : undefined);
        await j.next(main.getByRole("list", { name: "Pilot stages" }), "the pilot's stage");
        await j.shoot("results");
      });

      await j.step("Export the one-page summary", async () => {
        const button = main.getByRole("button", { name: "Results PDF" });
        await j.next(button);
        await button.click();
        // Offline there is no server to build the PDF: the app says so instead of doing nothing.
        await expect(main.getByText("Sample data: the PDFs are made by the API.")).toBeVisible();
      });
      j.open("Results match the line", "The Results sample (features/plans, offline) is its own pilot: day 1 is 4 Jan 2027 and repeat-fault MTTR is 48 → 37 min, while the line overview shows MTTR 52.8 → 31.5 min this week against the baseline (features/focus). Demo data (brief 147).");
    });
  });
}
