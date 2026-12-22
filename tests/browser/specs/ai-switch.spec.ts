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

/** Brief 323: a company made in guided setup starts with AI off; the setup step turns it on. */
test("guided setup asks about AI and turns it on", async ({ page }) => {
  await page.goto("/onboarding");
  await expect(page.locator('[aria-busy="false"]')).toBeVisible();
  await page.getByLabel("Company name").fill("Sample Snacks");
  await page.getByRole("button", { name: "Create company" }).click();
  await expect(page.getByRole("heading", { name: "Do you want AI turned on?" })).toBeVisible();
  await expect(page.locator("[data-ai-off]")).toBeVisible();
  await page.getByRole("button", { name: "Turn AI on" }).click();
  await expect(page.getByRole("heading", { name: "Name your first plant and line" })).toBeVisible();
  await expect(page.locator("[data-ai-off]")).toHaveCount(0);
});

/** Brief 323: with no AI, a nameplate can still be typed in. */
test("a nameplate can be typed in by hand", async ({ page }) => {
  await page.goto("/capture");
  await page.getByRole("button", { name: "Type it in instead" }).click();
  await expect(page.getByText("Typed by hand from the nameplate.")).toBeVisible();
  const save = page.getByRole("button", { name: "Save to machine" });
  await expect(save).toBeDisabled();
  await page.getByRole("textbox", { name: /as read/ }).fill("SAMPLE-100");
});
