import { expect, test } from "@playwright/test";

/**
 * Floor phone app (brief 205), mock mode: big-button home, a ticket made offline waits ("1 waiting to send") and goes
 * when the connection is back, the manual code fallback for scanning, high-contrast and text size, 390px and tablet landscape.
 */
test.describe("floor phone app", () => {
  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => { try { window.localStorage.removeItem("racklore.floor.outbox.v1"); } catch { /* none */ } });
  });

  test("home has five big buttons at 390px", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/floor");
    const home = page.getByTestId("floor-home");
    for (const name of ["My work", "Scan machine", "New ticket with photo", "Shift board", "Line book for this machine"]) {
      const b = home.getByRole("button", { name, exact: true });
      await expect(b).toBeVisible();
      expect((await b.boundingBox())!.height).toBeGreaterThanOrEqual(56);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(391);
  });

  test("a ticket made offline waits, then is sent when back online", async ({ page, context }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/floor");
    await page.evaluate(async () => { await navigator.serviceWorker?.ready; });
    await context.setOffline(true);
    await page.getByRole("button", { name: "New ticket with photo", exact: true }).click();
    await page.getByLabel("What is wrong?").fill("Offline jam at the capper");
    await page.getByRole("button", { name: "Save ticket" }).click();
    await expect(page.getByTestId("outbox-badge")).toHaveText("1 waiting to send");
    await context.setOffline(false);
    await expect(page.getByTestId("outbox-badge")).toHaveCount(0, { timeout: 20_000 });
    await page.goto("/tickets");
    await expect(page.getByText("Offline jam at the capper").first()).toBeVisible();
  });

  test("scan with the manual code fallback; a bad code is refused", async ({ page }) => {
    await page.goto("/floor");
    await page.getByRole("button", { name: "Scan machine", exact: true }).click();
    await page.getByRole("textbox").fill("not a code");
    await page.getByRole("button", { name: "Open", exact: true }).click();
    await expect(page.locator("main").getByRole("alert")).toBeVisible();
  });

  test("high contrast and text size toggles stick after a reload", async ({ page }) => {
    await page.goto("/floor");
    await page.getByTestId("contrast-toggle").click();
    await page.getByTestId("size-toggle").click();
    await page.reload();
    await expect(page.locator("[data-floor-contrast='on']")).toHaveCount(1);
    expect(await page.evaluate(() => document.documentElement.style.fontSize)).toBe("120%");
  });

  test("tablet landscape: home tiles sit in three columns", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/floor");
    const tiles = page.getByTestId("floor-home").locator(".grid > button");
    await expect(tiles.nth(2)).toBeVisible();
    const a = await tiles.nth(0).boundingBox();
    const c = await tiles.nth(2).boundingBox();
    expect(a && c && Math.abs(a.y - c.y) < 2, JSON.stringify({ a, c })).toBeTruthy();
  });

  test("shift board and my work open", async ({ page }) => {
    await page.goto("/floor?v=board");
    await expect(page.getByTestId("floor-board")).toBeVisible();
    await page.goto("/floor?v=work");
    await expect(page.getByTestId("my-phone")).toBeVisible();
  });
});
