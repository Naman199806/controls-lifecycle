import { expect, test } from "@playwright/test";

/**
 * Brief 185, offline demo: biggest loss -> "Act on this" -> a work order -> marked done -> the line page counts the
 * fault before and after and says "Too early" (0 of 14 days), in counts only.
 */
test("from the biggest loss to a fix that is being checked", async ({ page }) => {
  await page.goto("/lines/line-a1");
  const loss = page.getByRole("region", { name: /Biggest loss/ });
  await expect(loss).toContainText("stops");
  await loss.getByRole("button", { name: "Act on this" }).click();

  const form = page.getByRole("form", { name: "Act on this loss" });
  await expect(form.getByLabel("Likely cause")).toBeVisible();
  await form.getByLabel("What will be done?").fill("Re-aim the infeed sensor and add a guide rail");
  await form.getByLabel("Owner").selectOption({ label: "Maria Gomez" });
  await form.getByLabel("Due date").fill("2026-12-20");
  await form.getByRole("button", { name: "Make the work order" }).click();

  const made = page.getByRole("status").filter({ hasText: "made" });
  await expect(made).toContainText("Racklore counts this fault for 14 days before and after");
  await expect(page.getByRole("region", { name: "Fixes this month" })).toContainText("Not done yet");

  // The order is linked to the fault; mark it done.
  await made.getByRole("link").click();
  await expect(page.getByText("Biggest loss:").first()).toBeVisible();
  await page.getByRole("combobox", { name: /^Status/ }).filter({ visible: true }).selectOption({ label: "Done" });
  await expect(page.getByText(/→ Done/).first()).toBeVisible();

  await page.goto("/lines/line-a1");
  const fixes = page.getByRole("region", { name: "Fixes this month" });
  await expect(fixes).toContainText("Re-aim the infeed sensor");
  await expect(fixes).toContainText("Maria Gomez");
  await expect(fixes).toContainText(/Too early: 0 of 14 days/);
});
