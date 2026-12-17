import { expect, test } from "@playwright/test";

/**
 * Alerts people trust (brief 240), mock mode: acknowledge in one tap on the phone, every alert says why, the alert health page
 * names the noisy and chattering rules with a "tune this rule" link, and a mute needs a reason and shows as muted.
 */
test.describe("alerts people trust", () => {
  test("one tap acknowledges; the alert shows its count, chattering and why", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/me/alerts");
    const card = page.getByRole("region", { name: /Filler line 1 was down 40 min/ });
    await expect(card.getByText("7 times")).toBeVisible();
    await expect(card.getByText("Chattering")).toBeVisible();
    const why = card.getByLabel("Why this fired");
    await expect(why).toContainText("40 minutes reached the threshold of 30 minutes");
    await expect(why.getByRole("link", { name: "Tune this rule" })).toHaveAttribute("href", /\/alerts\/settings\?kind=line_down/);
    const ack = card.getByRole("button", { name: "I've got it" });
    expect((await ack.boundingBox())!.height).toBeGreaterThanOrEqual(40);
    await ack.click();
    await expect(card.getByText("Acknowledged")).toBeVisible();
    await expect(card.getByRole("button", { name: "I've got it" })).toHaveCount(0);
    await expect(card.getByRole("button", { name: "Resolved" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(391);
  });

  test("health page: who is buried, the noisiest rules, chattering and standing, each with a tune link", async ({ page }) => {
    await page.goto("/alerts/health");
    await expect(page.getByRole("heading", { name: "Alert health" })).toBeVisible();
    const people = page.getByRole("region", { name: "Alerts per person per hour" });
    await expect(people.getByRole("row", { name: /Sam Shift lead.*Too many/ })).toBeVisible();
    await expect(people.getByRole("row", { name: /Ben Backup.*Manageable/ })).toBeVisible();
    const noisy = page.getByRole("region", { name: "Noisiest rules" });
    await expect(noisy.getByRole("row", { name: /Line down.*Capper line 2.*139/ })).toBeVisible();
    await expect(page.getByRole("region", { name: "Chattering rules" }).getByText("Chattering", { exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: "Standing alerts" }).getByText("27 h")).toBeVisible();
    // narrowing to one line narrows every list
    await page.getByLabel("Where").selectOption({ label: "Filler line 1" });
    await expect(noisy.getByRole("row", { name: /Capper line 2/ })).toHaveCount(0);
    await expect(page.getByRole("region", { name: "Chattering rules" }).getByText("Nothing is chattering right now.")).toBeVisible();
    // "tune this rule" lands on that rule, on that line
    await noisy.getByRole("link", { name: /Tune this rule: OEE below target on Filler line 1/ }).click();
    await expect(page).toHaveURL(/\/alerts\/settings\?kind=oee_below_target&line=line-a1/);
    await expect(page.getByRole("status").filter({ hasText: "Tuning: OEE below target" })).toBeVisible();
    await expect(page.getByLabel("Line", { exact: true })).toHaveValue("line-a1");
  });

  test("a mute needs a reason, is listed as muted, and shows on the health page", async ({ page }) => {
    await page.goto("/alerts/settings?kind=line_down&line=line-a2");
    const mute = page.getByRole("region", { name: "Mute a rule" });
    const button = mute.getByRole("button", { name: "Mute", exact: true });
    await expect(button).toBeDisabled();
    await mute.getByLabel("Mute rule").selectOption("line_down");
    await mute.getByLabel("Mute reason").fill("ok");
    await expect(mute.getByRole("alert")).toContainText("Say why");
    await mute.getByLabel("Mute reason").fill("Sensor swap in progress");
    await expect(button).toBeEnabled();
    await button.click();
    const now = mute.getByLabel("Muted now");
    await expect(now.getByText("Muted", { exact: true })).toBeVisible();
    await expect(now).toContainText("Why: Sensor swap in progress");
    await expect(mute.getByLabel("Mute history")).toContainText("Muted Line down");
    // the rule is still on the health page, marked muted, never silently gone
    await page.getByRole("link", { name: "Alert health" }).click();
    await expect(page).toHaveURL(/\/alerts\/health/);
    const muted = page.getByRole("region", { name: "Muted rules" });
    await expect(muted).toContainText("Line down on Capper line 2");
    await expect(muted).toContainText("Why: Sensor swap in progress");
    // and it can be un-muted from the settings page (the audit keeps both entries)
    await page.getByRole("link", { name: "Alert settings" }).click();
    await page.getByLabel("Line", { exact: true }).selectOption("line-a2");
    await page.getByRole("button", { name: "Un-mute Line down" }).click();
    await expect(page.getByLabel("Muted now")).toContainText("Nothing is muted on this line.");
    await expect(page.getByLabel("Mute history")).toContainText("Un-muted Line down");
  });

  test("quiet hours by shift: add a window across midnight and save", async ({ page }) => {
    await page.goto("/alerts/settings?line=line-a1");
    const quiet = page.getByRole("region", { name: "Quiet hours" });
    await quiet.getByRole("button", { name: "Add a quiet window" }).click();
    await expect(quiet).toContainText("Night: 22:00 to 06:00 (past midnight)");
    await quiet.getByLabel("Quiet shift 1").fill("Third shift");
    await page.getByRole("button", { name: "Save line settings" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Saved" })).toBeVisible();
    await expect(quiet).toContainText("Third shift: 22:00 to 06:00");
  });
});
