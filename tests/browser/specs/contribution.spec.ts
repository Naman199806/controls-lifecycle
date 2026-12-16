import { expect, test } from "@playwright/test";

/**
 * Brief 229: contribution record and one-pagers. Mock project (offline web build, sample plant where you are the plant
 * manager, u-sam). The record with its sources and context, one one-pager on screen and in print, team collect and the
 * company switch.
 */

const FOOTER = "Decisions about people are made by managers and HR, not by this software.";

test.describe("contribution @ 1440", () => {
  test("a record: context beside each number, sources that link, the manager's note and who has looked", async ({ page }) => {
    await page.goto("/people/u-maria");
    await expect(page.getByRole("heading", { level: 1, name: "Maria Santos" })).toBeVisible();
    await expect(page.getByTestId("context")).toContainText("Line A1: OEE 52% (plant 61%)");
    const wins = page.getByTestId("group-wins");
    await expect(wins).toContainText("Verified minutes recovered");
    await expect(wins.getByTestId("metric-context").first()).toContainText("vs plant 61%");
    await wins.getByText("Sources (1)").first().click();
    await expect(wins.getByRole("link", { name: "Capper jam fix" }).first()).toHaveAttribute("href", "/projects/pr-capper");
    await page.getByRole("textbox", { name: "Manager's note" }).fill("Strong quarter on the capper");
    await page.getByTestId("note-manager").getByRole("button", { name: "Save note" }).click();
    await expect(page.getByTestId("note-manager").getByRole("status")).toHaveText("Saved");
    await expect(page.getByTestId("note-person").getByRole("textbox")).toHaveCount(0);      // not the manager's to write
    await expect(page.getByTestId("access-log")).toContainText("Viewed the record");
    await expect(page.getByTestId("contribution-footer")).toContainText(FOOTER);
  });

  test("a one-pager on screen and in print", async ({ page }) => {
    await page.goto("/people/u-maria/one-pager");
    const one = page.getByTestId("one-pager");
    await expect(one.getByRole("img", { name: /Verified wins over time/ })).toBeVisible();
    await expect(one.getByRole("img", { name: /Goals by status/ })).toBeVisible();
    await expect(one.getByRole("img", { name: /Work done by kind/ })).toBeVisible();
    await expect(one.getByRole("img", { name: "OEE" })).toBeVisible();
    await expect(one).toContainText("Capper jam fix");
    await expect(one).toContainText("Cut MTTR to 40 minutes");
    await page.emulateMedia({ media: "print" });
    await expect(one.getByRole("button", { name: "Print" })).toBeHidden();
    await expect(one.getByRole("img", { name: "OEE" })).toBeVisible();
    await expect(one.getByTestId("contribution-footer")).toContainText(FOOTER);
  });

  test("collect for my team, by name or department only, and the company switch", async ({ page }) => {
    await page.goto("/team/one-pagers");
    const rows = page.getByTestId("one-pager-row");
    await expect(rows).toHaveCount(3);
    await expect(rows.first()).toContainText("Maria Santos");
    await page.getByRole("combobox", { name: "People" }).selectOption({ label: "Everyone under me" });
    await expect(rows).toHaveCount(4);
    await expect(rows.first()).toContainText("Leo Park");
    await expect(page.getByRole("combobox", { name: "Order" }).locator("option")).toHaveText(["Name", "Department"]);
    await page.getByRole("combobox", { name: "Order" }).selectOption("department");
    await expect(rows.nth(2)).toContainText("Priya Nair");
    await page.getByRole("combobox", { name: "Who can use this" }).selectOption("off");
    await expect(page.getByText("turned off for this company")).toBeVisible();
    await expect(rows).toHaveCount(0);
  });
});
