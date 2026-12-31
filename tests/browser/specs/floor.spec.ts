import { expect, test, type Page } from "@playwright/test";

/**
 * Floor app (brief 110) in mock mode: print labels -> scan (open the label URL) -> machine card -> log work ->
 * offline (Playwright offline mode): the log waits on the device -> back online: it syncs. Also: the card opens
 * from the saved copy offline, and a revoked label opens nothing.
 * FLOOR_SCREENSHOTS=1 also saves phone and tablet screenshots to docs/screenshots/110/.
 */
const SHOTS = process.env.FLOOR_SCREENSHOTS === "1";
const shot = async (page: Page, name: string) => {
  if (SHOTS) await page.screenshot({ path: `../../docs/screenshots/110/${name}.png`, fullPage: true });
};

async function printAndGetCode(page: Page, machine = "Filler PLC cell"): Promise<string> {
  await page.goto("/floor/labels?line=line-a1");
  await page.getByRole("button", { name: "Print all labels" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Issued 3 label codes" })).toBeVisible();
  const row = page.getByRole("list", { name: "Machine labels" }).getByRole("listitem").filter({ hasText: machine });
  const code = (await row.getByTestId("label-code").textContent())?.trim() ?? "";
  expect(code).toMatch(/^[A-Za-z0-9_-]{22,64}$/);
  return code;
}

test.describe("floor app", () => {
  test("scan, card, log, offline queue, sync", async ({ page, context }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const code = await printAndGetCode(page);
    await shot(page, "labels-phone");

    // Scan: the label opens /floor/t/<code>, which lands on the machine card.
    await page.goto(`/floor/t/${code}`);
    const card = page.getByTestId("machine-card");
    await expect(card.getByRole("heading", { name: "Filler PLC cell", exact: true })).toBeVisible();
    await expect(card.getByRole("region", { name: "Open faults" })).toContainText("Filler stops on low air pressure");
    await expect(card.getByRole("region", { name: "Last fixes" }).getByRole("listitem")).toHaveCount(3);
    await expect(card.getByRole("region", { name: "Spares" })).toContainText(/on shelf/);
    await expect(card.getByRole("link", { name: /Clear a cap jam/ })).toBeVisible();
    await expect(page.getByTestId("sync-bar")).toContainText("All sent");
    await shot(page, "card-phone");

    // Start work, then log it.
    await card.getByRole("button", { name: "Start work" }).click();
    await card.getByRole("button", { name: /^Log work/ }).click();
    await page.getByLabel("What did you do?").fill("Replaced the air line at the regulator");
    await page.getByRole("button", { name: "Add a part" }).click();
    await page.getByLabel("Part 1 quantity").fill("2");
    await shot(page, "log-phone");
    await page.getByRole("button", { name: "Save log" }).click();
    const logged = page.getByRole("list", { name: "Logged here" });
    await expect(logged).toContainText("Replaced the air line at the regulator");
    await expect(page.getByTestId("sync-bar")).toContainText("All sent");

    // No signal: the log is kept on the device and shown as waiting.
    await context.setOffline(true);
    await expect(page.getByTestId("sync-bar")).toContainText("Offline");
    await page.getByTestId("machine-card").getByRole("button", { name: /^Log work/ }).click();
    await page.getByLabel("What did you do?").fill("Checked the guard switch, no signal here");
    await page.getByRole("button", { name: "Save log" }).click();
    await expect(page.getByTestId("sync-bar")).toContainText("Offline · 1 waiting to send");
    await expect(logged.getByRole("listitem").filter({ hasText: "Checked the guard switch" })).toContainText("Waiting to send");
    await shot(page, "offline-queue-phone");

    // Signal is back: it syncs by itself.
    await context.setOffline(false);
    await expect(page.getByTestId("sync-bar")).toContainText("All sent", { timeout: 15_000 });
    await expect(logged.getByRole("listitem").filter({ hasText: "Checked the guard switch" })).not.toContainText("Waiting to send");
  });

  test("a machine opened once works offline from the saved copy, after a reload", async ({ page, context }) => {
    const code = await printAndGetCode(page, "Cap press");
    await page.goto(`/floor/t/${code}`);
    await expect(page.getByTestId("machine-card").getByRole("heading", { name: "Cap press" })).toBeVisible();
    await page.evaluate(async () => { await navigator.serviceWorker?.ready; });
    await page.goto("/floor?v=scan");
    await expect(page.getByRole("list", { name: "Recent machines" })).toContainText("Cap press");

    await context.setOffline(true);
    await page.reload();                                         // served by the service worker
    await page.getByRole("list", { name: "Recent machines" }).getByRole("button", { name: /Cap press/ }).click();
    const card = page.getByTestId("machine-card");
    await expect(card.getByRole("heading", { name: "Cap press" })).toBeVisible();
    await expect(card).toContainText("Saved copy");
    await page.goto(`/floor/t/${code}`);                         // the scanned label, offline
    await expect(page.getByTestId("machine-card").getByRole("heading", { name: "Cap press" })).toBeVisible();
    await context.setOffline(false);
  });

  test("a revoked label opens nothing", async ({ page }) => {
    const code = await printAndGetCode(page, "Palletizing robot");
    const row = page.getByRole("list", { name: "Machine labels" }).getByRole("listitem").filter({ hasText: "Palletizing robot" });
    await row.getByRole("button", { name: "Revoke" }).click();
    await expect(page.getByRole("status").filter({ hasText: "label revoked" })).toBeVisible();
    await page.goto(`/floor/t/${code}`);
    await expect(page.getByRole("alert").filter({ hasText: "revoked" })).toBeVisible();
    await expect(page.getByTestId("machine-card")).toHaveCount(0);
  });

  test("tablet landscape: card in two columns, 48px targets", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    const code = await printAndGetCode(page);
    await page.goto(`/floor/t/${code}`);
    const card = page.getByTestId("machine-card");
    await expect(card.getByRole("heading", { name: "Filler PLC cell", exact: true })).toBeVisible();
    const faults = await card.getByRole("region", { name: "Open faults" }).boundingBox();
    const fixes = await card.getByRole("region", { name: "Last fixes" }).boundingBox();
    expect(faults && fixes && Math.abs(faults.y - fixes.y) < 2 && fixes.x > faults.x).toBeTruthy();
    for (const b of await card.getByRole("button").all()) expect((await b.boundingBox())!.height).toBeGreaterThanOrEqual(48);
    await shot(page, "card-tablet");
    await page.goto("/floor");
    await shot(page, "home-tablet");
  });
});
