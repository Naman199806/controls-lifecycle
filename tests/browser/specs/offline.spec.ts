import { expect, test } from "@playwright/test";

/** Brief 188: when the network goes away a quiet "Reconnecting…" bar shows; it leaves when the network is back. */
test("offline shows the Reconnecting bar and it clears when back online", async ({ page, context }) => {
  await page.goto("/lines");
  const bar = page.locator("[data-offline-bar]");
  await expect(bar).toHaveCount(0);
  await context.setOffline(true);
  await expect(bar).toBeVisible();
  await expect(bar).toContainText("Reconnecting…");
  await expect(page.locator("main#main")).toBeVisible(); // the page stays, no white screen
  await context.setOffline(false);
  await expect(bar).toHaveCount(0);
});
