import { expect, test } from "@playwright/test";

/**
 * Brief 313: map overlays and shift replay, mock project (offline web build, sample data). Each overlay marks every
 * machine in words and states its rule and source; a past shift replays with a slider and play; a phone gets the same.
 */
const URL = "/lines/line-a1/map";
const map = "[data-line-map]";

test.describe("map overlays @ 1440", () => {
  test("each overlay marks every machine and states its rule and source", async ({ page }) => {
    await page.goto(URL);
    const machines = page.locator(`${map} [data-machine]`);
    await expect(machines.first()).toBeVisible();
    const count = await machines.count();
    for (const [label, id, words] of [["Minutes lost", "heat", /min lost/], ["PM due", "pm", /PM/], ["Data health", "health", /tags/], ["Constraint", "constraint", /Constraint/]] as const) {
      const button = page.getByRole("button", { name: label, exact: true });
      await button.click();
      await expect(button).toHaveAttribute("aria-pressed", "true");
      await expect(page.locator(`${map} [data-mark="${id}"]`)).toHaveCount(count);
      await expect(page.locator(`${map} [data-mark="${id}"]`).first()).toContainText(words);
      await expect(page.locator("[data-overlay-rules]")).toContainText(`${label}: `);
      await expect(page.locator("[data-overlay-rules]")).toContainText("Source:");
      await button.click();
      await expect(page.locator(`${map} [data-mark="${id}"]`)).toHaveCount(0);
    }
  });

  test("a past shift replays: slider, play at speed, states and marks follow, then back to live", async ({ page }) => {
    await page.goto(URL);
    await expect(page.locator(`${map} [data-machine]`).first()).toBeVisible();
    await page.getByRole("button", { name: "Minutes lost", exact: true }).click();
    await page.getByRole("button", { name: "Replay a shift" }).click();
    await expect(page.getByText("Replay, not live")).toBeVisible();
    const slider = page.getByRole("slider", { name: "Time in the shift" });
    const time = page.locator("[data-replay-time]");
    const start = await time.innerText();
    const lost = page.locator(`${map} [data-mark="heat"]`);
    await expect(lost.first()).toHaveText("0 min lost");
    await slider.focus();
    await page.keyboard.press("End");
    await expect(time).not.toHaveText("");
    await expect(lost.filter({ hasText: /^[1-9]\d* min lost/ }).first()).toBeVisible();
    await page.keyboard.press("Home");
    await expect(time).toHaveText(start);
    // 45 minutes in, the second machine has stopped and a neighbour waits for it.
    for (let i = 0; i < 50; i++) await page.keyboard.press("ArrowRight");
    await expect(page.locator(`${map} [data-state="faulted"]`)).toHaveCount(1);
    await expect(page.locator(`${map} [data-state="blocked"], ${map} [data-state="starved"]`).first()).toBeVisible();
    // A stop is as old as it was at that moment of the shift, not as old as it is today.
    await expect(page.getByText(/Faulted \d{1,2} min/).first()).toBeVisible();
    await page.getByRole("combobox", { name: "Replay speed" }).selectOption("60");
    const before = await time.innerText();
    await page.getByRole("button", { name: "Play", exact: true }).click();
    await expect(time).not.toHaveText(before);
    await page.getByRole("button", { name: "Pause", exact: true }).click();
    const shift = page.getByRole("combobox", { name: "Shift" });
    await shift.selectOption({ index: 1 });
    await expect(shift).toHaveValue(await shift.locator("option").nth(1).getAttribute("value") ?? "");
    await page.getByRole("button", { name: "Back to live" }).click();
    await expect(page.getByText("Replay, not live")).toHaveCount(0);
  });

  test("the floor TV has no overlay controls", async ({ page }) => {
    await page.goto(`${URL}?kiosk=1`);
    await expect(page.locator(`${map} [data-machine]`).first()).toBeVisible();
    await expect(page.locator("[data-overlays]")).toHaveCount(0);
  });
});

test.describe("map overlays @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test("the phone list carries the marks and the replay, with nothing scrolling sideways", async ({ page }) => {
    await page.goto(URL);
    const list = page.getByRole("list", { name: "Machines in flow order" });
    await expect(list).toBeVisible();
    await page.getByRole("button", { name: "PM due", exact: true }).tap();
    await expect(list.locator('[data-mark="pm"]')).toHaveCount(await list.getByRole("listitem").count());
    await page.getByRole("button", { name: "Replay a shift" }).tap();
    await expect(page.getByRole("slider", { name: "Time in the shift" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  });
});
