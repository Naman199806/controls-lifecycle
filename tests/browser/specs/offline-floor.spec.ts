import { expect, test, type Locator, type Page } from "@playwright/test";

/**
 * Brief 294, mock mode, 390 px: the floor works without Wi-Fi. A work-order update made offline waits on the phone, survives
 * a reload, and is sent when the connection is back; someone else closing the order shows as a conflict in plain words;
 * the line screen (TV) keeps showing after a reload with no signal and has nothing to sign out of.
 */
test.use({ viewport: { width: 390, height: 844 } });

/** The worker controls the page and has kept this page's copy, so a reload with no signal opens it. The first visit installs the
 *  worker; the next one (a reload, or any later open) is answered through it and kept with its data request. */
async function workerReady(page: Page, ready: Locator) {
  await page.evaluate(async () => { await navigator.serviceWorker?.ready; });
  await expect.poll(() => page.evaluate(() => !!navigator.serviceWorker?.controller)).toBe(true);
  await page.reload();
  await expect(ready).toBeVisible();
  await expect.poll(() => page.evaluate((p) => caches.open("floor-v4-rsc").then((c) => c.keys()).then((ks) => ks.filter((k) => new URL(k.url).pathname === p).length), new URL(page.url()).pathname), { timeout: 15_000 }).toBeGreaterThan(0);
}

async function firstOrder(page: Page) {
  const row = page.getByTestId("my-order").first();
  await expect(row).toBeVisible();
  const select = row.getByRole("combobox");
  const label = (await select.getAttribute("aria-label")) ?? "";
  const number = label.replace("Status of ", "");
  const was = await select.inputValue();
  const to = was === "in_progress" ? "waiting:parts" : "in_progress";
  return { row, select, number, was, to };
}

test.describe("offline floor (brief 294)", () => {
  test("a work-order update made offline waits, survives a reload, and syncs when back online", async ({ page, context }) => {
    await page.goto("/my-work");
    await workerReady(page, page.getByTestId("my-order").first());
    const o = await firstOrder(page);
    await context.setOffline(true);
    await expect(page.getByTestId("offline-line")).toContainText(/^Offline, showing \d\d:\d\d$/);
    await o.select.selectOption(o.to);
    const panel = page.getByTestId("waiting-panel");
    await expect(panel).toContainText("1 waiting to send");
    await expect(panel).toContainText("nothing is on the server until it sends");
    // A reload with no signal: the page opens from the saved copy and the waiting item is still there.
    await page.reload();
    await expect(page.getByTestId("my-order").first()).toBeVisible();
    await expect(page.getByTestId("waiting-panel")).toContainText("1 waiting to send");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(391);
    await context.setOffline(false);
    await expect(page.getByTestId("waiting-panel")).toHaveCount(0, { timeout: 25_000 });
    await expect(page.getByLabel(`Status of ${o.number}`)).toHaveValue(o.to);
  });

  test("an order someone else closed meanwhile is a conflict in plain words, and stays until dismissed", async ({ page, context }) => {
    await page.goto("/my-work");
    await workerReady(page, page.getByTestId("my-order").first());
    const o = await firstOrder(page);
    // Make the store persist (it holds the seed in memory until the first change): a harmless online change on the same order.
    await o.select.selectOption(o.to === "in_progress" ? "waiting:vendor" : "in_progress");
    await expect.poll(() => page.evaluate(() => window.localStorage.getItem("racklore.tickets.v1"))).toBeTruthy();
    const base = await page.getByLabel(`Status of ${o.number}`).inputValue();
    const mine = base === "in_progress" ? "waiting:parts" : "in_progress";
    await context.setOffline(true);
    await page.getByLabel(`Status of ${o.number}`).selectOption(mine);
    await expect(page.getByTestId("waiting-panel")).toContainText("1 waiting to send");
    // Someone else closes it (another phone, synced into this store while we were offline).
    await page.evaluate((number) => {
      const all = JSON.parse(window.localStorage.getItem("racklore.tickets.v1") ?? "[]") as Array<Record<string, unknown>>;
      for (const t of all) if (t.number === number) { t.status = "done"; t.close_reason = "fixed"; t.updated_at = new Date().toISOString(); }
      window.localStorage.setItem("racklore.tickets.v1", JSON.stringify(all));
      window.dispatchEvent(new StorageEvent("storage", { key: "racklore.tickets.v1" }));
    }, o.number);
    await context.setOffline(false);
    const conflict = page.getByTestId("queue-conflict");
    await expect(conflict).toContainText("Someone else", { timeout: 25_000 });
    await expect(conflict).toContainText(o.number);
    await expect(conflict).toContainText("was not applied");
    await page.reload();
    await expect(page.getByTestId("queue-conflict")).toBeVisible();          // not lost on reload
    await page.getByRole("button", { name: "Got it" }).click();
    await expect(page.getByTestId("waiting-panel")).toHaveCount(0);
  });

  test("the handover page opens offline from the saved copy", async ({ page, context }) => {
    await page.goto("/lines/line-4/shift");
    await workerReady(page, page.locator("main#main"));
    await context.setOffline(true);
    await page.reload();
    await expect(page.locator("main#main")).toBeVisible();
    await expect(page.getByTestId("offline-banner").or(page.locator("[data-offline-bar]")).first()).toBeVisible();
  });

  test("the floor TV screen is a kiosk: no links, no sign-out, still showing after a reload with no signal", async ({ page, context }) => {
    await page.goto("/screen/line-4?t=emb_samplescreentoken01");
    await workerReady(page, page.getByTestId("line-screen"));
    await context.setOffline(true);
    await page.reload();
    await expect(page.getByTestId("line-screen")).toBeVisible();
    const screen = page.getByTestId("line-screen");
    await expect(screen.getByRole("button")).toHaveCount(0);
    await expect(screen.getByRole("link")).toHaveCount(0);
    await expect(page.getByText(/sign out/i)).toHaveCount(0);
    await context.setOffline(false);
    await expect(page.getByTestId("line-screen")).toBeVisible();
  });
});
