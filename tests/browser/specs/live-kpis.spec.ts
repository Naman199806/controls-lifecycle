import { expect, test } from "@playwright/test";

/**
 * Live numbers you can act on (brief 284), mock mode. The simulated line alternates every quarter hour between a quiet
 * line and a stopped filler, so the clock is fixed to see each: 08:05 UTC is quiet, 08:20 UTC is stopped.
 */
const QUIET = new Date("2026-12-01T08:05:00Z");
const STOPPED = new Date("2026-12-01T08:20:00Z");

test.describe("live KPIs", () => {
  test("OEE for the shift, explained on click, and no card while the line is fine", async ({ page }) => {
    await page.clock.setFixedTime(QUIET);
    await page.goto("/lines/line-a1/live");
    const kpis = page.getByTestId("live-kpis");
    await expect(kpis).toBeVisible();
    await expect(kpis.getByTestId("live-oee")).toContainText("%");
    await expect(kpis.getByTestId("live-availability")).toContainText("%");
    await expect(page.getByTestId("act-now-card")).toHaveCount(0);
    await kpis.getByTestId("live-oee").getByRole("button").click();
    await expect(page.locator("[data-explain-popover]")).toBeVisible();
  });

  test("a long stop shows one act-now card with the last fix, the crew and an Open a ticket button", async ({ page }) => {
    await page.clock.setFixedTime(STOPPED);
    await page.goto("/lines/line-a1/live");
    const card = page.getByTestId("act-now-card");
    await expect(card).toBeVisible();
    await expect(card.getByTestId("act-now-title")).toContainText("stopped");
    await expect(card.getByTestId("act-now-last-fix")).toContainText("Replaced infeed star wheel");
    await expect(card.getByTestId("act-now-crew")).toContainText("Priya N");
    await expect(card.getByRole("link", { name: "Open a ticket" })).toHaveAttribute("href", /\/tickets\/new\?.*machine=mach-filler/);
    // one story (brief 387): the machine the card names is the one whose own card says stopped
    await expect(page.locator("#live-mach-filler")).toContainText("Stopped for 1 h 10 min");
  });

  test("the owner can edit the line's limits", async ({ page }) => {
    await page.clock.setFixedTime(QUIET);
    await page.goto("/lines/line-a1/live");
    await page.getByTestId("thresholds").locator("summary").click();
    await page.getByLabel("Behind plan percent").fill("0");
    await page.getByRole("button", { name: "Save limits" }).click();
    await expect(page.getByRole("status").filter({ hasText: "between 1 and 100" })).toBeVisible();
    await page.getByLabel("Behind plan percent").fill("15");
    await page.getByRole("button", { name: "Save limits" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Saved." })).toBeVisible();
  });

  test("the floor phone shows the same live numbers and push is off until chosen", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.clock.setFixedTime(STOPPED);
    await page.goto("/floor/labels?line=line-a1");
    await page.getByRole("button", { name: "Print all labels" }).click();
    const code = (await page.getByTestId("label-code").first().textContent())?.trim() ?? "";
    await page.goto(`/floor/t/${code}`);
    const strip = page.getByTestId("floor-live-strip");
    await expect(strip.getByTestId("act-now-card")).toBeVisible();
    await expect(strip.getByTestId("live-oee")).toContainText("%");
    await expect(strip.getByRole("checkbox")).not.toBeChecked();
  });
});
