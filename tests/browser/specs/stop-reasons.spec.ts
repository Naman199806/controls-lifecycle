import { expect, test, type Page } from "@playwright/test";

/**
 * Stop reasons at the machine (brief 211), in mock mode: the open stops queue, a reason in two taps, a fixed-rule
 * suggestion, split and merge, a reason given with no signal that waits and then sends, the coverage number on the
 * line home, and phone and tablet layouts. The sample stops are made in features/stop-reasons/mock.ts.
 */
const PAGE = "/floor/stops?m=sample-machine";
const cards = (page: Page) => page.getByTestId("stop-card");

async function noOverflow(page: Page) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
  expect(wide, "the page must not scroll sideways").toBe(false);
}

test.describe("stop reasons at the machine", () => {
  test("the queue lists stops with no reason, newest first, with duration and a suggestion from the fault map", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(PAGE);
    await expect(cards(page)).toHaveCount(4);
    await expect(cards(page).first()).toContainText("14 min");
    await expect(cards(page).first()).toContainText("Fault F21");
    await expect(cards(page).first()).toContainText("needs a reason now");
    const sug = cards(page).first().getByTestId("suggestion");
    await expect(sug).toContainText("Suggested: Jam at infeed (fault F21)");
    await expect(sug).toContainText("mapped to this reason");
    await expect(cards(page).nth(1)).not.toContainText("Suggested");
    await noOverflow(page);
  });

  test("two taps give a reason: the stop, then a tile; the most used reason is first", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(PAGE);
    const card = cards(page).nth(1);
    await card.getByRole("button", { name: "Give a reason" }).click();
    const tiles = page.getByTestId("reason-tile");
    await expect(tiles).toHaveCount(6);
    await expect(tiles.first()).toHaveText("Label roll empty");
    for (const t of await tiles.all()) expect((await t.boundingBox())!.height).toBeGreaterThanOrEqual(48);
    await tiles.first().click();
    await expect(page.getByTestId("reason-saved")).toContainText("Label roll empty saved");
    await expect(cards(page)).toHaveCount(3);
    await expect(page.getByTestId("reason-sync")).toContainText("All reasons sent");
    await noOverflow(page);
  });

  test("a suggestion is only saved when the operator confirms it", async ({ page }) => {
    await page.goto(PAGE);
    await expect(cards(page)).toHaveCount(4);
    await cards(page).first().getByRole("button", { name: "Confirm: Jam at infeed" }).click();
    await expect(page.getByTestId("reason-saved")).toContainText("Jam at infeed saved");
    await expect(cards(page)).toHaveCount(3);
  });

  test("search finds a reason that is not among the tiles, and a note goes with it", async ({ page }) => {
    await page.goto(PAGE);
    await cards(page).nth(2).getByRole("button", { name: "Give a reason" }).click();
    await page.getByRole("button", { name: "Add a note or photo (optional)" }).click();
    await page.getByLabel("Note").fill("belt slipped");
    await page.getByLabel("Or search all reasons").fill("slow");
    await page.getByTestId("reason-result").filter({ hasText: "Running slow" }).click();
    await expect(page.getByTestId("reason-saved")).toContainText("Running slow saved");
    await expect(cards(page)).toHaveCount(3);
  });

  test("split cuts one stop into two parts that are asked about on their own", async ({ page }) => {
    await page.goto(PAGE);
    const first = cards(page).first();
    await first.getByRole("button", { name: "Two causes: split" }).click();
    await page.getByRole("button", { name: "Split here" }).click();
    await expect(page.getByTestId("reason-saved")).toContainText("Split in two");
    await expect(cards(page).filter({ hasText: "Part 1 of 2" })).toHaveCount(1);
    await expect(cards(page).filter({ hasText: "Part 2 of 2" })).toHaveCount(1);
    await expect(cards(page)).toHaveCount(5);
  });

  test("two short stops with one cause are merged under one reason", async ({ page }) => {
    await page.goto(PAGE);
    const card = cards(page).filter({ hasText: /\b4 min/ }).filter({ hasNotText: /\b14 min/ }).first();
    await card.getByRole("button", { name: /Same cause as 1 nearby/ }).click();
    await page.getByTestId("merge-panel").getByRole("button", { name: "Waiting for product" }).click();
    await expect(page.getByTestId("reason-saved")).toContainText("saved for 2 stops");
    await expect(cards(page)).toHaveCount(2);
  });

  test("no signal: the reason waits on the phone, then sends when the connection is back", async ({ page, context }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(PAGE);
    await expect(cards(page)).toHaveCount(4);
    await context.setOffline(true);
    await expect(page.getByTestId("reason-sync")).toContainText("No signal");
    await cards(page).nth(1).getByRole("button", { name: "Give a reason" }).click();
    await page.getByTestId("reason-tile").first().click();
    await expect(page.getByTestId("reason-sync")).toContainText("1 reason waiting to send");
    await expect(cards(page)).toHaveCount(3);
    await context.setOffline(false);
    await expect(page.getByTestId("reason-sync")).toContainText("All reasons sent", { timeout: 20_000 });
    await expect(cards(page)).toHaveCount(3);
    await page.goto("/floor");
    await expect(page.getByTestId("reasons-badge")).toHaveCount(0);
  });

  test("the floor home links to the stops, and the line home shows the share of downtime with a reason", async ({ page }) => {
    await page.goto("/floor");
    await expect(page.getByTestId("floor-stops-tile")).toBeVisible();
    await page.goto(PAGE);
    await cards(page).first().getByRole("button", { name: "Confirm: Jam at infeed" }).click();
    await expect(page.getByTestId("reason-sync")).toContainText("All reasons sent");
    await page.goto("/lines/line-a1");
    const cov = page.getByTestId("stop-coverage");
    await expect(cov).toBeVisible();
    await expect(page.getByTestId("stop-coverage-pct")).toHaveText("75%");
    await expect(cov).toContainText("Unplanned downtime minutes");
  });

  test("tablet: tiles sit three to a row and nothing scrolls sideways", async ({ page }) => {
    await page.setViewportSize({ width: 820, height: 1180 });
    await page.goto(PAGE);
    await cards(page).nth(1).getByRole("button", { name: "Give a reason" }).click();
    const boxes = await page.getByTestId("reason-tile").evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().top)));
    expect(new Set(boxes).size).toBe(2);
    await noOverflow(page);
  });
});
