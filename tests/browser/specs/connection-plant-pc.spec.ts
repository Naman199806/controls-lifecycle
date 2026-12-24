import { expect, test } from "@playwright/test";

/** Brief 334, mock mode: what the web says between making a connection and setting it up on the plant PC. */
test("a new connection waits for its password on the plant PC and shows the command to type", async ({ page }) => {
  await page.goto("/settings/integrations/connections");
  await page.getByRole("button", { name: "Connect a line" }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Line").selectOption({ index: 1 });
  await dialog.getByRole("radio", { name: /PLC \(direct\)/ }).check();
  await dialog.getByPlaceholder("Filler PLC").fill("Sample filler PLC");
  await dialog.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("heading", { name: "Sample filler PLC" })).toBeVisible();
  await expect(page.getByText("Waiting for its password on the plant PC").first()).toBeVisible();
  await expect(page.getByText(/collector\.exe" connection set conn-/)).toBeVisible();
  await page.getByRole("button", { name: "Simulate the collector test" }).click();
  await expect(page.getByText("Tested, not mapped")).toBeVisible();
  await expect(page.getByText("Waiting for its password on the plant PC")).toHaveCount(0);
});
