import { expect, test } from "@playwright/test";

/**
 * Handover in two minutes (brief 259), mock mode: the draft is built from the shift's own data with a source link on
 * every line, the engineer strikes a line, adds a note and pins "watch this", sends, the incoming lead acknowledges
 * with one tap, and the last handover shows on the line screen. Nothing here writes to a plant system.
 */
const LINE = "/lines/line-a1";

test.describe("handover in two minutes", () => {
  test("draft, edit, send, acknowledge, show on the line screen", async ({ page }) => {
    await page.goto(`${LINE}/shift`);
    await expect(page.getByRole("heading", { name: "Draft from this shift's data" })).toBeVisible();

    // The draft: top stops, open tickets, parts and actions, each linked to where it came from.
    const stops = page.getByRole("region", { name: "Top stops" }).first();
    await expect(stops.getByRole("link", { name: /Top loss 1: Filler 1, Bottle jam, 30 min/ })).toHaveAttribute("href", "/machines/m-filler");
    await expect(page.getByRole("region", { name: "Open tickets" }).first().getByRole("link", { name: /Infeed jam on Filler 1/ })).toHaveAttribute("href", "/incidents/inc-demo");
    await expect(page.getByRole("region", { name: "Open actions" }).first()).toContainText("Replace infeed cam");

    // Edit: strike a line, add a note, pin one line and the note.
    await page.getByRole("checkbox", { name: /Keep: Part used: 1756-IF16/ }).uncheck();
    await page.getByLabel("Add a note").fill("Cam is worn, replace it first");
    await page.getByRole("button", { name: "Add note" }).click();
    await page.getByRole("button", { name: /Watch this: Cam is worn/ }).click();
    await page.getByRole("button", { name: /Watch this: Incident open: Infeed jam/ }).click();

    const next = page.getByRole("region", { name: "What the next shift will read" });
    await expect(next.getByRole("region", { name: "Watch this" })).toContainText("Cam is worn, replace it first");
    await expect(next.getByRole("region", { name: "Watch this" })).toContainText("Infeed jam on Filler 1");
    await expect(next).not.toContainText("1756-IF16");

    // The edits survive a reload of the page.
    await page.reload();
    await expect(page.getByRole("checkbox", { name: /Keep: Part used: 1756-IF16/ })).not.toBeChecked();
    await expect(page.getByRole("button", { name: /Watch this: Cam is worn/ })).toHaveAttribute("aria-pressed", "true");

    // Send needs a name and the safety count.
    const send = page.getByRole("button", { name: "Send handover" });
    await expect(send).toBeDisabled();
    await page.getByLabel("Your name (outgoing)").fill("Ana");
    await page.getByLabel("Safety events (outgoing)").fill("0");
    await send.click();
    await expect(page.getByText("Signed: waiting for the incoming lead").first()).toBeVisible();
    await expect(page.getByRole("region", { name: "Watch this" }).first()).toContainText("Cam is worn, replace it first");

    // One tap for the incoming lead.
    await page.getByLabel("Your name").filter({ visible: true }).first().fill("Raj");
    await page.getByRole("button", { name: "Acknowledge handover" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Acknowledged by Raj on" })).toBeVisible();

    // The line screen shows the last handover in big type, and Escape leaves it.
    await page.getByRole("button", { name: "Show on the line screen" }).click();
    const tv = page.getByTestId("handover-screen");
    await expect(tv).toContainText("Cam is worn, replace it first");
    await expect(tv).toContainText("taken over by Raj");
    const size = await tv.getByRole("heading", { name: /Watch this/ }).evaluate((el) => parseFloat(getComputedStyle(el).fontSize));
    expect(size).toBeGreaterThanOrEqual(48);
    await page.keyboard.press("Escape");
    await expect(tv).toBeHidden();
  });

  test("a note can be removed, and a struck line can be brought back", async ({ page }) => {
    await page.goto(`${LINE}/shift`);
    await page.getByLabel("Add a note").fill("Check the photo eye");
    await page.keyboard.press("Enter");
    const next = page.getByRole("region", { name: "What the next shift will read" });
    await expect(next).toContainText("Check the photo eye");
    await page.getByRole("button", { name: "Remove note: Check the photo eye" }).click();
    await expect(next).not.toContainText("Check the photo eye");
    const box = page.getByRole("checkbox", { name: /Keep: Part used: 1756-IF16/ });
    await box.uncheck();
    await expect(next).not.toContainText("1756-IF16");
    await box.check();
    await expect(next).toContainText("1756-IF16");
  });
});
