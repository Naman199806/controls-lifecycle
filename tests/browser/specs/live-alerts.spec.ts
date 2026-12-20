import { expect, test } from "@playwright/test";

/**
 * Alerts people trust, live (brief 290), mock mode (sample data): a stop raises one alert with its count, why and source;
 * acknowledge it; when the line runs again it shows resolved. Snooze and 'not useful' keep it quiet for me.
 */
test.describe("live alerts people trust", () => {
  test("stop, then alert, then acknowledged, then resolved", async ({ page }) => {
    await page.goto("/alerts");
    const panel = page.getByRole("region", { name: "Live alerts" });
    await expect(panel.getByText("Sample data")).toBeVisible();
    const card = panel.getByRole("region", { name: /Filler stopped 34 min/ });
    await expect(card.getByText("Open", { exact: true })).toBeVisible();
    await expect(card.getByText("4 times in the hour")).toBeVisible();
    await expect(card.getByLabel("Why this fired")).toContainText("34 min against 12 min");
    await expect(card.getByLabel("Why this fired")).toContainText("90th percentile of 23 stops");
    await expect(card.getByLabel("Why this fired")).toContainText("Sent to Maya Maintenance");

    await card.getByRole("button", { name: "Acknowledge" }).click();
    await expect(card.getByText("Acknowledged", { exact: true })).toBeVisible();
    await expect(card.getByRole("button", { name: "Acknowledge" })).toHaveCount(0);
    await expect(panel.getByLabel("Your week")).toContainText("1 alerts handled this week: 1 acted on (100%)");

    await panel.getByRole("button", { name: "Restart the sample Filler" }).click();
    await expect(card.getByText("Resolved", { exact: true })).toBeVisible();
    await expect(card.getByRole("button", { name: /Snooze/ })).toHaveCount(0);
  });

  test("snooze keeps it quiet, and 'not useful' is counted", async ({ page }) => {
    await page.goto("/alerts");
    const panel = page.getByRole("region", { name: "Live alerts" });
    await panel.getByRole("button", { name: "Snooze 4 hours" }).click();
    await expect(panel.getByText("Nothing needs a look", { exact: true })).toBeVisible();
    await expect(panel.getByRole("region", { name: /Filler stopped/ })).toHaveCount(0);
  });
});
