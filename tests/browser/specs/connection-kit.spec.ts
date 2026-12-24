import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";

/**
 * Real-plant connection kit (brief 275), mock mode, on the seeded "Filler line 1 KepServer" connection:
 * browse + search, bulk-map by name pattern, a 5-minute preview, and per-signal health with a diagnostic file that
 * holds no secrets. The connectors themselves are tested against real servers in
 * packages/integrations/plantkit/tests (CI: .github/workflows/plantkit-real-servers.yml).
 */
const PAGE = "/settings/integrations/connections?id=conn-1";

test.describe("connection kit", () => {
  test("search, map by name pattern, preview 5 minutes", async ({ page }) => {
    await page.goto(PAGE);
    await page.getByRole("button", { name: /Map signals/ }).click();

    await page.getByLabel("Search signals").fill("temperature");
    await expect(page.getByText("1 of 7 shown")).toBeVisible();
    await page.getByLabel("Search signals").fill("");

    await page.getByLabel("Name pattern").fill("**/Temperature");
    await page.getByLabel("Role for the pattern").selectOption("speed");
    // Speed is already mapped for this machine, so the pattern is refused with the reason, nothing silently merged.
    await expect(page.getByText(/already has speed/)).toBeVisible();

    await page.getByLabel("Name pattern").fill("**/Recipe");
    await page.getByLabel("Role for the pattern").selectOption("fault_code");
    await expect(page.getByText(/already has fault code/)).toBeVisible();

    await page.getByLabel("Name pattern").fill("**/nothing-like-this");
    await expect(page.getByText("No signal matches that pattern yet.")).toBeVisible();

    await page.getByRole("button", { name: /Preview/ }).click();
    await expect(page.getByText("Preview the last 5 minutes")).toBeVisible();
  });

  test("health shows each signal's age and a diagnostic file without secrets", async ({ page }) => {
    await page.goto(PAGE);
    await expect(page.getByText("Why it is stale")).toBeVisible();
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download diagnostic file" }).click(),
    ]);
    expect(download.suggestedFilename()).toMatch(/^connection-conn-1-\d{12}\.json$/);
    const text = readFileSync((await download.path())!, "utf8");
    const bundle = JSON.parse(text);
    expect(bundle.connection.endpoint_label).toBe("Filler line 1 KepServer");
    expect(bundle.signals.length).toBeGreaterThan(0);
    expect(text).not.toMatch(/hunter2|BEGIN [A-Z ]*PRIVATE KEY|bearer\s+\S{8,}/i);
  });
});

test("brief 334: a new connection waits for its password on the plant PC and shows the command to type", async ({ page }) => {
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
  await expect(page.getByText("Waiting for its password on the plant PC")).toHaveCount(0);
  await expect(page.getByText("Tested, not mapped")).toBeVisible();
});
