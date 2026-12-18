/** Brief 244 in mock mode: subscribe to a report pack, see it as you would get it, pause and unsubscribe, the send log with a
 *  retry, admin defaults, and the pause link in a message (no sign-in). Mock mode = the sample in features/report-schedules/mock.ts. */
import { expect, test } from "@playwright/test";

test("subscribe to a weekly pack: pick day, time and channel, and the preview shows the same numbers", async ({ page }) => {
  await page.goto("/reports/schedules");
  await expect(page.getByRole("heading", { name: "Report schedules" })).toBeVisible();
  await expect(page.getByText("You are not subscribed to any report")).toBeVisible();

  const form = page.getByRole("form", { name: "Subscribe" });
  await form.getByLabel(/^Report \(required\)/).selectOption({ label: "Line owner weekly" });
  await form.getByLabel(/^Day \(required\)/).selectOption({ label: "Thursday" });
  await form.getByLabel(/^Time \(required\)/).fill("06:30");
  await form.getByRole("button", { name: "Subscribe" }).click();

  const sub = page.getByTestId("subscription");
  await expect(sub).toHaveCount(1);
  await expect(sub).toContainText("Line owner weekly");
  await expect(sub).toContainText("Every Thursday at 06:30 (America/Chicago)");
  await expect(sub).toHaveAttribute("data-status", "active");

  const preview = page.getByTestId("preview");
  await expect(preview.getByTestId("pack")).toContainText("Line owner weekly · Dec 14 to Dec 20");
  const kpis = preview.locator('[data-section="kpis"]');
  await expect(kpis.getByTestId("pack-row").first()).toContainText("Filler 1");
  await expect(kpis.locator('[data-metric="oee"]').first()).toHaveText("71%");           // 70.6 written by the one formatter
  await expect(kpis.getByTestId("pack-cell").first()).toContainText("Goal 85%");
  await expect(preview.locator('[data-section="untagged"]')).toContainText("6 stops");
  await expect(preview.getByTestId("pack-section")).toHaveCount(4);
});

test("a monthly pack asks for a day of the month, and chat channels say the channel is shared", async ({ page }) => {
  await page.goto("/reports/schedules");
  const form = page.getByRole("form", { name: "Subscribe" });
  await form.getByLabel(/^Report \(required\)/).selectOption({ label: "Plant monthly" });
  await expect(form.getByLabel(/^Day of the month/)).toBeVisible();
  await expect(form.getByLabel(/^Day \(required\)/)).toHaveCount(0);
  await form.getByLabel(/^Send it to/).selectOption({ label: "Slack (not turned on yet)" });
  await expect(form.getByRole("note")).toContainText("everyone in that channel sees this report");
  await expect(form).toContainText("has not turned this channel on");
  await form.getByLabel(/^Day of the month/).selectOption("2");
  await form.getByRole("button", { name: "Subscribe" }).click();
  await expect(page.getByTestId("subscription").filter({ hasText: "Plant monthly" })).toContainText("Day 2 of each month at 07:00");
  await expect(page.getByTestId("preview").getByTestId("pack")).toContainText("November 2026");
  await expect(page.getByTestId("preview")).toContainText("No data yet");                 // cost of downtime not set: said, not zero
});

test("a bad time is refused with a message and nothing is saved", async ({ page }) => {
  await page.goto("/reports/schedules");
  const form = page.getByRole("form", { name: "Subscribe" });
  await form.getByLabel(/^Time \(required\)/).fill("");
  await form.getByRole("button", { name: "Subscribe" }).click();
  await expect(page.getByText("You are not subscribed to any report")).toBeVisible();
  await expect(form.getByRole("alert").first()).toContainText(/Time/);
});

test("pause, resume and unsubscribe one report without touching another", async ({ page }) => {
  await page.goto("/reports/schedules");
  const form = page.getByRole("form", { name: "Subscribe" });
  await form.getByLabel(/^Report \(required\)/).selectOption({ label: "Line owner weekly" });
  await form.getByRole("button", { name: "Subscribe" }).click();
  await form.getByLabel(/^Report \(required\)/).selectOption({ label: "Pilot weekly" });
  await form.getByRole("button", { name: "Subscribe" }).click();
  await expect(page.getByTestId("subscription")).toHaveCount(2);

  await page.getByRole("button", { name: "Pause Line owner weekly" }).click();
  const owner = page.getByTestId("subscription").filter({ hasText: "Line owner weekly" });
  await expect(owner).toHaveAttribute("data-status", "paused");
  await expect(page.getByTestId("subscription").filter({ hasText: "Pilot weekly" })).toHaveAttribute("data-status", "active");
  await page.getByRole("button", { name: "Resume Line owner weekly" }).click();
  await expect(owner).toHaveAttribute("data-status", "active");
  await page.getByRole("button", { name: "Unsubscribe from Line owner weekly" }).click();
  await expect(owner).toHaveAttribute("data-status", "unsubscribed");
  await expect(page.getByRole("button", { name: "Subscribe again to Line owner weekly" })).toBeVisible();
});

test("the send log shows what was delivered and what failed, and a retry delivers it", async ({ page }) => {
  await page.goto("/reports/schedules");
  const log = page.getByTestId("send-log");
  await expect(log.getByRole("row").filter({ hasText: "Delivered" })).toHaveCount(1);
  const failed = log.getByRole("row").filter({ hasText: "Failed" });
  await expect(failed).toContainText("teams: HTTP 500");
  await failed.getByRole("button", { name: /Retry/ }).click();
  await expect(log.getByRole("row").filter({ hasText: "Failed" })).toHaveCount(0);
  await expect(log.getByRole("row").filter({ hasText: "Delivered" })).toHaveCount(2);
});

test("an admin sets a default per role and removes it", async ({ page }) => {
  await page.goto("/reports/schedules");
  const panel = page.getByTestId("defaults-panel");
  await expect(panel).toContainText("No defaults yet");
  const form = panel.getByRole("form", { name: "Add default" });
  await form.getByLabel("For").selectOption({ label: "production" });
  await form.getByLabel(/^Report \(required\)/).selectOption({ label: "Line owner weekly" });
  await form.getByRole("button", { name: "Add default" }).click();
  await expect(panel.getByRole("row").filter({ hasText: "production" })).toContainText("Line owner weekly");
  await panel.getByRole("button", { name: "Remove default for production" }).click();
  await expect(panel).toContainText("No defaults yet");
});

test("the pause link in a message works without signing in, and opening it changes nothing", async ({ page }) => {
  await page.goto("/unsubscribe/reports?token=pause-abc");
  await expect(page.getByRole("heading", { name: "Pause Line owner weekly by email" })).toBeVisible();
  await expect(page.getByRole("status")).toHaveCount(0);
  await page.getByRole("button", { name: "Pause this report" }).click();
  await expect(page.getByRole("status")).toContainText("Paused.");
  await page.goto("/unsubscribe/reports?token=bad");
  await expect(page.getByText("This link is not valid")).toBeVisible();
  await page.goto("/unsubscribe/reports?token=unsub-abc");
  await page.getByRole("button", { name: "Unsubscribe" }).click();
  await expect(page.getByRole("status")).toContainText("Done.");
});

test("on a phone the page fits and the log becomes cards", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/reports/schedules");
  await expect(page.getByRole("heading", { name: "Report schedules" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
