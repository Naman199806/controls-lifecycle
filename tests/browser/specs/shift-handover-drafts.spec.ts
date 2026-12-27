import { expect, test } from "@playwright/test";

/**
 * Shift handover that writes itself (brief 289), mock mode, at 390 wide: the draft is built from the shift's records
 * with a source link on every line, the outgoing lead types a note, signs, the incoming lead acknowledges, and the
 * history finds the handover by a word. Nothing here writes to a plant system.
 */
const LINE = "/lines/line-a1";
test.use({ viewport: { width: 390, height: 844 } });

test("shift ends, draft, sign, acknowledge, find it in the history", async ({ page }) => {
  await page.goto(`${LINE}/handover`);
  await expect(page.getByRole("heading", { name: "Shift handover" })).toBeVisible();
  await expect(page.getByRole("main").getByText("Sample data")).toBeVisible();

  await page.getByRole("button", { name: "Draft handover for the last shift" }).click();
  const card = page.getByRole("article");
  await expect(card.getByRole("region", { name: "Still down or open" }).getByRole("link", { name: /Infeed jam/ })).toHaveAttribute("href", "/incidents/inc-demo");
  await expect(card.getByRole("region", { name: "Safety alarms" })).toContainText("Guard door open");
  await expect(card.getByRole("region", { name: "Biggest losses" })).toContainText("Bottle jam: 30 min in 3 stops");
  await expect(card).toContainText("No AI wrote this");

  // Phone first: nothing is wider than the screen.
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);

  await card.getByLabel("Note for the next shift").fill("Capper gearbox is noisy");
  await card.getByRole("button", { name: "Save notes" }).click();
  const sign = card.getByRole("button", { name: "Sign handover" });
  await expect(sign).toBeDisabled();
  await card.getByLabel("Your name").fill("Ana");
  await expect(sign).toBeDisabled();                                                  // safety is not answered yet (brief 359)
  await card.getByRole("region", { name: "Safety", exact: true }).getByRole("button", { name: "None reported" }).click();
  await sign.click();
  await expect(page.getByRole("status").filter({ hasText: "not acknowledged yet" })).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: "signed by Ana: Waiting 0 min" })).toBeVisible();

  await card.getByLabel("Your name").fill("Raj");
  await card.getByRole("button", { name: "Acknowledge handover" }).click();
  await expect(page.getByText("acknowledged by Raj")).toBeVisible();

  await page.getByRole("search").getByRole("searchbox", { name: "Search handovers" }).fill("gearbox");
  await page.getByRole("search").getByRole("button", { name: "Search" }).click();
  await expect(page.getByRole("link", { name: /Shift Early|Shift Day|Shift Night/ })).toHaveCount(1);
  await page.getByRole("search").getByRole("searchbox", { name: "Search handovers" }).fill("zzzz");
  await page.getByRole("search").getByRole("button", { name: "Search" }).click();
  await expect(page.getByText("No handover matches that search.")).toBeVisible();
});

test("a signed handover waiting for the incoming lead shows on the line page", async ({ page }) => {
  await page.goto(`${LINE}/handover`);
  await page.getByRole("button", { name: "Draft handover for the last shift" }).click();
  await page.getByRole("article").getByRole("button", { name: "None reported" }).click();
  await page.getByRole("article").getByLabel("Your name").fill("Ana");
  await page.getByRole("article").getByRole("button", { name: "Sign handover" }).click();
  await page.getByRole("navigation", { name: "Line sections" }).getByRole("link", { name: "Overview" }).click();
  await expect(page.getByRole("status").filter({ hasText: "to be acknowledged" })).toContainText("signed by Ana");
});
