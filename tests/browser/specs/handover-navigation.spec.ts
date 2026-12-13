import { expect, test } from "@playwright/test";

/**
 * Shift handover (brief 180), mock mode: one Handover page per line and shift, one-tap acknowledgement,
 * the daily meeting as the same page for the last 24 h with decisions and owners, and the old URLs.
 */
const LINE = "/lines/line-a1";

test.describe("shift handover", () => {
  test("a handover with open stops: what stopped, what is open, notes, copy as text", async ({ page }) => {
    await page.goto(`${LINE}/shift`);
    await expect(page.getByRole("heading", { name: "Shift handover", level: 1 })).toBeVisible();
    await expect(page.getByText("40 min unplanned in 3 stops")).toBeVisible();
    await expect(page.getByText("Top loss 1: Filler 1, Bottle jam, 30 min in 2 stops").first()).toBeVisible();
    await expect(page.getByText("Incident open: Infeed jam on Filler 1").first()).toBeVisible();
    await expect(page.getByText("Open action: Replace infeed cam").first()).toBeVisible();
    await expect(page.getByText("Part used: 1756-IF16").first()).toBeVisible();
    await expect(page.getByRole("heading", { name: "Notes from the outgoing supervisor" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Print" })).toBeVisible();
    await page.getByText("Copy as text", { exact: true }).last().click();
    await expect(page.getByLabel("Handover as text")).toHaveValue(/What stopped[\s\S]*Still open[\s\S]*Notes from the outgoing supervisor/);
  });

  test("outgoing signs, incoming acknowledges with one tap; who and when are recorded", async ({ page }) => {
    await page.goto(`${LINE}/shift`);
    await page.getByText("Full shift report: SQDC, edit and sign").click();
    await page.getByLabel("Your name").first().fill("Ana");
    await page.getByLabel("Safety events this shift").fill("0");
    await page.getByLabel("Lead notes for the next shift").fill("Cam is worn, replace it first");
    await page.getByRole("button", { name: "Save changes" }).click();
    await page.getByRole("button", { name: "Sign the report" }).click();
    await expect(page.getByText("Signed: waiting for the incoming lead").first()).toBeVisible();

    await page.getByLabel("Your name").filter({ visible: true }).first().fill("Raj");
    await page.getByRole("button", { name: "Acknowledge handover" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Acknowledged by Raj on" })).toBeVisible();
    await expect(page.getByText("Cam is worn, replace it first").first()).toBeVisible();
  });

  test("daily view: all shifts of the last 24 h and decisions with owners", async ({ page }) => {
    await page.goto(`${LINE}/shift?view=day`);
    await expect(page.getByRole("heading", { name: "Daily meeting", level: 1 })).toBeVisible();
    await expect(page.getByRole("region", { name: /Shift .* handover/ }).first()).toBeVisible();
    await page.getByRole("textbox", { name: "Decision" }).fill("Replace the infeed cam on Sunday");
    await page.getByRole("textbox", { name: "Owner" }).fill("Ana");
    await page.getByRole("button", { name: "Add decision" }).click();
    const list = page.getByRole("list", { name: "Decisions and owners" });
    await expect(list).toContainText("Replace the infeed cam on Sunday");
    await expect(list).toContainText("Ana");
  });

  test("old URLs redirect to the handover", async ({ page }) => {
    await page.goto(`${LINE}/meeting`);
    await expect(page).toHaveURL(/\/lines\/line-a1\/shift\?view=day$/);
    await expect(page.getByRole("heading", { name: "Daily meeting", level: 1 })).toBeVisible();
    await page.goto(`${LINE}/meeting?view=tv`);
    await expect(page).toHaveURL(/\/shift\?view=day&screen=tv$/);
    await expect(page.getByText("Last 24 hours")).toBeVisible();
    await page.goto(`${LINE}/shift?report=rep-demo`);
    await expect(page.getByRole("heading", { name: "Shift handover", level: 1 })).toBeVisible();
  });
});
