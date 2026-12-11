import { expect, test } from "@playwright/test";
import { WIDTHS, runJourney } from "../../journeys/journey";

/**
 * Journey 3, the maintenance manager's week (docs/journeys.md): repeat stops, open work, parts at risk, the review
 * queue, approve one item, see it reflected where it appears.
 */
const NO_WORKSPACE = "No workspace fits a maintenance manager: Manager has no Review or Spares in its sidebar, Maintenance has no Review or line pages. The journey uses Line engineer, the full sidebar.";

for (const size of WIDTHS) {
  test(`maintenance manager's week @ ${size.width}`, async ({ page }, info) => {
    await runJourney(page, info, "Maintenance manager's week", size)(async (j) => {
      await j.as({ persona: "engineer", home_line_id: "line-a1" });
      const main = page.getByRole("main");
      // On a phone the sidebar sits behind the menu button; on a desk it is always there.
      // Brief 162: modules sit in sections that fold open; open the module's section when it is shut.
      const nav = async (name: string | RegExp, section?: string) => {
        if (j.phone) {
          const menu = page.getByRole("button", { name: /^(Open menu|Menu|More)$/ }).first();
          await menu.click();
        }
        const primary = page.getByRole("navigation", { name: "Primary" });
        if (section) {
          const head = primary.getByRole("button", { name: new RegExp(`^${section}`) });
          if ((await head.getAttribute("aria-expanded")) === "false") await head.click();
        }
        return primary.getByRole("link", { name });
      };
      j.open("Pick a workspace", NO_WORKSPACE);
      const queueCount = async () =>
        ((await main.getByText(/^\d+\s*waiting$/).filter({ visible: true }).first().innerText()).match(/(\d+)/)?.[1] ?? "");

      await j.step("Open Home and the line", async () => {
        await j.start("/");
        await j.go(main.getByRole("link", { name: "Open the line" }), /\/lines\/line-a1$/);
      });

      await j.step("Repeat stops: the line's recurring problems", async () => {
        const recurring = main.getByRole("link", { name: /^Recurring / }).first();
        await j.go(recurring, /\/incidents\/inc-pal-2\/report\?id=rep-8d-1$/, async () => {
          await expect(main.getByText(/8D|Palletizer drops cartons/).filter({ visible: true }).first()).toBeVisible();
        }, "The line page lists recurring problems under the cockpit and live machines: far down, most of all on a phone.");
        await page.goBack();
      });
      j.open("Repeat stops across the line", "There is no list of repeat stops (same fault, same machine, 14 days) on main: brief 140 defines the rule. Only problem-solving reports marked recurring are shown.");

      await j.step("Open work: the open incidents", async () => {
        const tile = main.getByRole("link", { name: /^Open incidents and actions/ });
        await j.next(tile, "Open incidents and actions");
        j.remember("Open incidents on Filler line 1", (await tile.innerText()).match(/actions\s*(\d+)/)?.[1] ?? "", "the line overview");
        await j.go(tile, /\/incidents$/);
        const open = main.getByRole("link", { name: /^Open Sev/ });
        await expect(open.first()).toBeVisible();
        j.remember("Open incidents on Filler line 1", String(await open.count()), "the incident list");
      });

      await j.step("Parts at risk: spares to buy", async () => {
        await j.go(await nav("Spares", "Parts"), /\/spares/, async () => {
          await expect(page.getByRole("heading", { level: 1, name: "Spares to buy" })).toBeVisible();
        });
        const critical = main.getByText("Critical", { exact: true }).filter({ visible: true }).first().locator("..");
        await j.next(critical, "Critical spares");
      });

      let waiting = 0;
      await j.step("Open the review queue", async () => {
        const link = await nav(/^Review/, "Improve");
        const badge = (await link.innerText()).match(/\d+/)?.[0] ?? "";
        await j.go(link, /\/review$/, async () => {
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
        const link = await nav(/^Review/, "Improve");
        await expect(link, "the sidebar badge shows one fewer").toContainText(String(waiting - 1));
        j.remember("Review items waiting after approving one", (await link.innerText()).match(/\d+/)?.[0] ?? "", "the sidebar badge");
        if (j.phone) await page.keyboard.press("Escape");
        await j.shoot("review-approved");
      });
    });
  });
}
