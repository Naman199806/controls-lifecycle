/** Brief 225 in mock mode: the cascade tree from company to person, agreeing a proposal, the scorecard on a phone and
 *  a check-in. You are the sample's maintenance lead. */
import { expect, test } from "@playwright/test";

test("the company goal cascades down to each person, coloured by status, and the split is checked", async ({ page }) => {
  await page.goto("/goals");
  const rows = page.getByRole("list", { name: "Goal cascade" }).getByRole("button");
  await expect(rows).toHaveCount(6);
  await expect(rows.nth(0)).toContainText("Company: Recover downtime minutes");
  await expect(rows.nth(0)).toHaveAttribute("data-depth", "0");
  await expect(rows.filter({ hasText: "Ana Ruiz" })).toHaveAttribute("data-depth", "4");
  await expect(rows.filter({ hasText: "Ana Ruiz" })).toContainText("Off track");
  await expect(rows.nth(0)).toContainText("On track");

  await rows.filter({ hasText: "Packaging maintenance" }).click();
  await expect(page.getByRole("dialog")).toContainText("20 short of the 520 target");
});

test("a proposal is accepted and the change is kept in its history", async ({ page }) => {
  await page.goto("/goals");
  await page.getByRole("button", { name: /Ben Osei/ }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Accept" }).click();
  await expect(dialog.getByRole("region", { name: "History" })).toContainText("accepted by Sam Reyes");
});

test("my scorecard on a phone, with a check-in prefilled with the movement", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/me/scorecard");
  for (const name of ["My goals", "Since last week", "Overdue tickets", "My KPIs", "My projects"])
    await expect(page.getByRole("region", { name })).toBeVisible();
  await expect(page.getByRole("region", { name: "Overdue tickets" })).toContainText("#1042");
  await expect(page.getByRole("region", { name: "My KPIs" })).toContainText("No data yet");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);

  await page.getByRole("region", { name: "My goals" }).getByRole("button", { name: "Check in" }).click();
  const dialog = page.getByRole("dialog", { name: "Recover downtime minutes" });   // the closed nav drawer is a dialog too
  await expect(dialog).toContainText("Went from 570 to 515 min");
  await dialog.getByRole("textbox", { name: "Why" }).fill("New filler guide fitted on Tuesday.");
  await dialog.getByRole("button", { name: "Save check-in" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Check-in saved." })).toBeVisible();
});
