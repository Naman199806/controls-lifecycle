import { expect, test } from "@playwright/test";

/** Brief 188: a route that throws, or does not exist, never leaves a white screen. */
test("an unknown route shows a way home, inside the app", async ({ page }) => {
  await page.goto("/this-route-does-not-exist");
  await expect(page.getByRole("heading", { name: "We could not find that page" })).toBeVisible();
  await page.getByRole("link", { name: "Go to Home" }).click();
  await expect(page).toHaveURL(/\/$/);
});

test("a page that throws shows Try again and a link home, and Try again recovers", async ({ page }) => {
  // On the client-side move to Machines, the list render throws (React re-renders once before giving up, so twice); after Try again it renders normally.
  await page.addInitScript(() => {
    const w = window as unknown as { __boom?: number };
    const orig = Array.prototype.map;
    Array.prototype.map = function (this: unknown[], ...args: Parameters<typeof orig>) {
      if (w.__boom && w.__boom > 0) {
        w.__boom--;
        throw new Error("Synthetic render failure");
      }
      return orig.apply(this, args);
    } as typeof orig;
  });
  await page.goto("/lines");
  await expect(page.locator("main#main")).toBeVisible();
  await page.waitForLoadState("networkidle");
  await page.evaluate(() => { (window as unknown as { __boom: number }).__boom = 2; });
  await page.evaluate(() => (window as unknown as { next: { router: { push: (u: string) => void } } }).next.router.push("/machines"));
  const boundary = page.locator("[data-route-error]");
  await expect(boundary).toBeVisible();
  await expect(boundary.getByRole("button", { name: "Try again" })).toBeVisible();
  await expect(boundary.getByRole("link", { name: "Go to Home" })).toBeVisible();
  await expect(boundary).not.toContainText(/Traceback|at .*\.tsx?:\d+/);
  await boundary.getByRole("button", { name: "Try again" }).click();
  await expect(page.locator("[data-route-error]")).toHaveCount(0);
  await expect(page.locator("main#main")).toBeVisible();
});
