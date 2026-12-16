import { expect, test } from "@playwright/test";

/**
 * Brief 233: the line owner's cockpit. Mock project (offline web build, sample lines): cards in "needs me most" order,
 * the written rule, one-click actions, a line without data, the Owner tab, and 0 and 1 owned lines.
 */

for (const [name, viewport] of [["desktop", { width: 1440, height: 900 }], ["phone", { width: 390, height: 844 }]] as const) {
  test.describe(`my lines, ${name}`, () => {
    test.use({ viewport });

    test("three lines, the one that needs me most first, with the rule written on the page", async ({ page }) => {
      await page.goto("/my-lines");
      const cards = page.getByTestId("line-card");
      await expect(cards).toHaveCount(3);
      await expect(cards.first()).toContainText("Filler line 1");
      await expect(cards.first()).toContainText("96 min");
      await expect(cards.first()).toContainText("Goal 75%");
      await expect(page.getByTestId("rule")).toContainText("Needs me most");
      await expect(cards.first().getByRole("link", { name: "Tag stops" })).toHaveAttribute("href", "/floor/stops?l=line-a1");
      await expect(cards.first().getByRole("link", { name: "Approve change" })).toBeVisible();
      await expect(cards.nth(2).getByTestId("connect").getByRole("link", { name: "Connect data" })).toHaveAttribute("href", "/lines/line-a3/data");
      await page.getByRole("checkbox", { name: "Send me this every Monday morning" }).check();
      await expect(page.getByRole("checkbox", { name: "Send me this every Monday morning" })).toBeChecked();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    });

    test("a line opens on the Owner tab with people, handover and wins", async ({ page }) => {
      await page.goto("/my-lines");
      await page.getByRole("link", { name: "Filler line 1" }).click();
      await expect(page).toHaveURL(/\/my-lines\/line-a1/);
      await expect(page.getByRole("navigation", { name: "Line views" }).getByText("Owner")).toHaveAttribute("aria-current", "page");
      await expect(page.getByRole("region", { name: "People on this line" })).toContainText("Dotted line");
      await expect(page.getByRole("region", { name: "Shift handover" })).toContainText("infeed guide");
      await expect(page.getByRole("region", { name: "Verified wins this week" })).toContainText("Servo capper retrofit");
    });

    test("an owner with one line, and with none", async ({ page }) => {
      await page.addInitScript(() => window.localStorage.setItem("rl:my-lines-sample", "1"));
      await page.goto("/my-lines");
      await expect(page.getByTestId("line-card")).toHaveCount(1);
      await page.addInitScript(() => window.localStorage.setItem("rl:my-lines-sample", "0"));
      await page.reload();
      await expect(page.getByText("You own no lines yet")).toBeVisible();
      await expect(page.getByTestId("line-card")).toHaveCount(0);
    });
  });
}
