import { expect, test } from "@playwright/test";
import { WIDTHS, runJourney } from "../../journeys/journey";

/**
 * Journey 3, the maintenance manager's week (docs/journeys.md): repeat stops (the line's biggest loss), open stops,
 * parts at risk, the review
 * queue, approve one item, see it reflected where it appears.
 */
const NO_WORKSPACE = "No role fits a maintenance manager (brief 183): Line owner has Review but no Spares, Maintenance has Spares but no Review. The journey starts as Line owner and switches to Maintenance for the spares.";

for (const size of WIDTHS) {
  test(`maintenance manager's week @ ${size.width}`, async ({ page }, info) => {
    await runJourney(page, info, "Maintenance manager's week", size)(async (j) => {
      await j.as({ persona: "engineer", home_line_id: "line-a1" });
      const main = page.getByRole("main");
      // The sidebar by role and name (j.sidebar): on a phone it opens the menu first.
      const nav = (name: string | RegExp) => j.sidebar(name);
      j.open("Pick a role", NO_WORKSPACE);
      const queueCount = async () =>
        ((await main.getByText(/^\d+\s*waiting$/).filter({ visible: true }).first().innerText()).match(/(\d+)/)?.[1] ?? "");

      await j.step("Open Home and the line", async () => {
        await j.start("/");
        await j.go(main.getByRole("link", { name: "Open the line" }), /\/lines\/line-a1$/);
      });

      await j.step("Repeat stops: the biggest loss, what to fix first", async () => {
        // Since brief 143 the line Overview leads with the repeat stop that cost the most time this week.
        const loss = main.getByRole("region", { name: "Biggest loss" });
        await j.next(loss, "the biggest loss card");
        await expect(loss, "the card counts the repeat stops and their minutes").toContainText(/\d+ stops?, \d[\d,.]* (min|h)/);
        // Brief 167: the loss is the same one Home names (Cap jam, last 7 days); nothing is open on the cap press yet.
        await expect(loss, "the card says its window").toContainText(/Last 7 days, \d+ \w+ to \d+ \w+/);
        await expect(loss).toContainText("Nothing open on Cap press for this yet.");
        await j.go(loss.getByRole("link", { name: "See its history" }), /\/machines\/mach-press\/history$/);
      });
      j.open("Repeat stops across the line", "Nothing in the app links to the repeat stops found in work orders (/work-orders/stops, brief 149): the Biggest loss card names one fault, the full list is reached only by URL.");

      await j.step("Open work: the open stops", async () => {
        // The step before ends on the cap press history page; come back to the line Overview.
        await page.goBack();
        await expect(page).toHaveURL(/\/lines\/line-a1$/);
        const stops = main.getByTestId("dt-line-open-stops").locator("[data-testid=dt-row],[data-testid=dt-card]").filter({ visible: true });
        await expect(stops.first()).toBeVisible();
        const onOverview = String(await stops.count());
        await j.go(main.getByRole("navigation", { name: "Line sections" }).getByRole("link", { name: "Work" }), /\/lines\/line-a1\/work$/);
        const summary = await main.getByRole("status").filter({ hasText: / open: / }).first().innerText();
        j.remember("Open stops on Filler line 1", summary.match(/(\d+) stops?\b/)?.[1] ?? "0", "the line's Work page");
        // Brief 246: Incidents is not in Production's sidebar (docs/departments.md); a line owner opens it by search.
        await page.keyboard.press("Control+k");
        await page.getByRole("combobox", { name: /Search machines/ }).fill("Incidents");
        await j.go(page.getByRole("listbox", { name: "Search results" }).getByRole("option", { name: /^Incidents/ }).first(), /\/incidents$/);
        const open = main.getByRole("link", { name: /^Open Sev/ });
        await expect(open.first()).toBeVisible();
        j.remember("Open stops on Filler line 1", String(await open.count()), "the incident list");
        j.remember("Open stops on Filler line 1", onOverview, "the line overview's Open stops");
      });

      await j.step("Parts at risk: spares to buy", async () => {
        await j.switchRole("maintenance");
        await j.go(await nav(/^Spares/), /\/spares/, async () => {   // 246: Maintenance sidebar names it Spares
          await expect(page.getByRole("heading", { level: 1, name: "Spares to buy" })).toBeVisible();
        });
        const critical = main.getByText("Critical", { exact: true }).filter({ visible: true }).first().locator("..");
        await j.next(critical, "Critical spares");
      });

      let waiting = 0;
      await j.step("Open the review queue", async () => {
        await j.switchRole("engineer");
        // Brief 231: Review is a tab of Weekly review; the sidebar badge sits on Weekly review.
        const link = await nav(/^Weekly review/);
        const badge = (await link.innerText()).match(/\d+/)?.[0] ?? "";
        await j.go(link, /\/lines\/line-a1\/review$/);
        await j.go(page.getByRole("navigation", { name: "Weekly review tabs" }).getByRole("link", { name: /^Review/ }), /localhost:\d+\/review$/, async () => {
          await expect(page.getByRole("heading", { level: 1, name: "Review queue" })).toBeVisible();
        });
        const header = await queueCount();
        waiting = Number(header);
        j.remember("Review items waiting", header, "the review queue");
        if (badge) j.remember("Review items waiting", badge, "the sidebar badge");
      });

      await j.step("Approve one item", async () => {
        // Open the oldest suggestion (on a phone its details show only once it is tapped), then confirm it.
        await main.getByRole("button", { name: /^lifecycle\s*1756-L61\b/i }).click();
        const confirm = main.getByRole("button", { name: "Confirm", exact: true }).filter({ visible: true }).first();
        await j.next(confirm, "Confirm", j.phone ? "On a phone the selected suggestion's Confirm button sits under the whole queue list." : undefined);
        await confirm.click();
        await expect(main.getByText(new RegExp(`^${waiting - 1}$`)).filter({ visible: true }).first()).toBeVisible();
      });

      j.open("Badge while on the queue", "The sidebar Review badge refetches only on navigation (components/shell/use-pending-count.ts), so it shows the old count until you leave the page. features/review now fires \"review:changed\"; the shell listener is an integration note.");

      await j.step("See it reflected: the queue count and the sidebar badge", async () => {
        await expect(main.getByText(/^Confirmed 1756-L61\./).filter({ visible: true })).toBeVisible();
        await expect.poll(async () => Number(await queueCount()), { message: "the queue header shows one fewer" }).toBe(waiting - 1);
        j.remember("Review items waiting after approving one", String(waiting - 1), "the review queue");
        // The badge refetches when the page changes (shell: usePendingCount); open Home and read it there.
        await j.go(await nav("Home"), /\/$/);
        const link = await nav(/^Weekly review/);
        await expect(link, "the sidebar badge shows one fewer").toContainText(String(waiting - 1));
        j.remember("Review items waiting after approving one", (await link.innerText()).match(/\d+/)?.[0] ?? "", "the sidebar badge");
        if (j.phone) await page.keyboard.press("Escape");
        await j.shoot("review-approved");
      });
    });
  });
}
