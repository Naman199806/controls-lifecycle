import { expect, test } from "@playwright/test";

/** Brief 188: a route that throws, or does not exist, never leaves a white screen. */
test("an unknown route shows a way home, inside the app", async ({ page }) => {
  await page.goto("/this-route-does-not-exist");
  await expect(page.getByRole("heading", { name: "We could not find that page" })).toBeVisible();
  await page.getByRole("link", { name: "Go to Home" }).click();
  await expect(page).toHaveURL(/\/$/);
});

test("a page that throws shows Try again and a link home, and Try again recovers", async ({ page }) => {
  // Make the next list render on the Machines page throw once, then behave normally.
  await page.addInitScript(() => {
    const w = window as unknown as { __boom?: boolean };
    w.__boom = location.pathname.startsWith("/machines");
    const orig = Array.prototype.map;
    Array.prototype.map = function (this: unknown[], ...args: Parameters<typeof orig>) {
      if (w.__boom && new Error().stack?.includes("machine")) {
        w.__boom = false;
        throw new Error("Synthetic render failure");
      }
      return orig.apply(this, args);
    } as typeof orig;
  });
  await page.goto("/machines");
  const boundary = page.locator("[data-route-error]");
  await expect(boundary).toBeVisible();
  await expect(boundary.getByRole("button", { name: "Try again" })).toBeVisible();
  await expect(boundary.getByRole("link", { name: "Go to Home" })).toBeVisible();
  await expect(boundary).not.toContainText(/Traceback|at .*\.tsx?:\d+/);
  await boundary.getByRole("button", { name: "Try again" }).click();
  await expect(page.locator("[data-route-error]")).toHaveCount(0);
  await expect(page.locator("main#main")).toBeVisible();
});
