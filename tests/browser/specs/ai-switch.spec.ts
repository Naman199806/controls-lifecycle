import { expect, test } from "@playwright/test";

/** Brief 321 on the mock build (sample data): an admin turns AI off and every screen says so. */
test("turn AI off in security settings and every screen says so", async ({ page }) => {
  await page.goto("/settings/security");
  const card = page.getByRole("region", { name: "AI features" }).or(page.getByLabel("AI features"));
  await card.getByRole("button", { name: "Turn AI off" }).click();
  await expect(card.getByRole("button", { name: "Turn AI on" })).toBeVisible();
  await expect(page.locator("[data-ai-off]")).toContainText("AI is off for your company.");

  await page.getByRole("navigation", { name: "Settings" }).getByRole("link", { name: /^Team/ }).click();
  await expect(page).toHaveURL(/settings\/team/);
  await expect(page.locator("[data-ai-off]")).toBeVisible();
});
