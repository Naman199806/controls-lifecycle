import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 286: the ten-minute sales demo on the sample plant. Eight stops, Next and Back, skippable, presenter notes
 * behind a toggle, "Sample plant" on every screen, reset in one click. Offline mock build; skipped on the stack project.
 */
const TOTAL = 8;
const STOPS: [string, RegExp][] = [
  ["The live floor", /\/lines\/line-a1\/live$/],
  ["An act-now card", /\/lines\/line-a1$/],
  ["The fix found from last time", /\/machines\/mach-press\/history$/],
  ["The work order", /\/tickets\/seed-3$/],
  ["The weekly review", /\/lines\/line-a1\/review$/],
  ["Every number explained", /\/my-lines$/],
  ["The pilot scorecard", /\/go-live\/pilot-proof$/],
  ["The trust page", /\/trust$/],
];
const card = (page: Page) => page.getByRole("dialog").filter({ has: page.getByText(/^Step \d+ of \d+/) });
const next = (page: Page) => card(page).getByRole("button", { name: "Next" }).click();

async function expectStop(page: Page, i: number) {
  const [title, url] = STOPS[i];
  await expect(page).toHaveURL(url);
  await expect(card(page).getByText(`Step ${i + 1} of ${TOTAL}`)).toBeVisible();
  await expect(card(page).getByRole("heading", { name: title })).toBeVisible();
  await expect(page.getByTestId("sample-plant-badge")).toHaveText("Sample plant");
}

test.describe("Sales demo", () => {
  test.beforeEach(({}, info) => { test.skip(info.project.name === "stack", "The demo runs on the mock build."); });

  for (const vp of [{ width: 1280, height: 800 }, { width: 820, height: 1180 }]) {
    test(`eight stops with Next and Back at ${vp.width}px`, async ({ page }) => {
      await page.setViewportSize(vp);
      await page.goto("/?tour=demo");
      for (let i = 0; i < TOTAL; i++) {
        await expectStop(page, i);
        const c = card(page);
        await expect(c.getByRole("button", { name: i < TOTAL - 1 ? "Next" : "Finish" })).toBeVisible();
        const box = await c.boundingBox();
        expect(box && box.x >= 0 && box.x + box.width <= vp.width && box.y >= 0 && box.y + box.height <= vp.height).toBe(true);
        if (i < TOTAL - 1) await next(page);
      }
      await page.keyboard.press("ArrowLeft");
      await expectStop(page, TOTAL - 2);
      await page.keyboard.press("ArrowRight");
      await expectStop(page, TOTAL - 1);
      await card(page).getByRole("button", { name: "Finish" }).click();
      await expect(card(page)).toHaveCount(0);
    });
  }

  test("presenter notes are hidden until the toggle, then say what to say and what to ask", async ({ page }) => {
    await page.goto("/?tour=demo");
    await expectStop(page, 0);
    await expect(page.locator("[data-presenter-notes]")).toHaveCount(0);
    await card(page).getByRole("button", { name: "Presenter notes" }).click();
    const notes = page.locator("[data-presenter-notes]");
    await expect(notes).toContainText("Say:");
    await expect(notes).toContainText("Ask:");
    await next(page);
    await expectStop(page, 1);
    await expect(page.locator("[data-presenter-notes]")).toContainText("cap press");   // stays on, new stop's notes
    await card(page).getByRole("button", { name: "Hide presenter notes" }).click();
    await expect(page.locator("[data-presenter-notes]")).toHaveCount(0);
  });

  test("Escape skips the demo, and the first-day tour is untouched", async ({ page }) => {
    await page.goto("/?tour=demo");
    await expectStop(page, 0);
    await page.keyboard.press("Escape");
    await expect(card(page)).toHaveCount(0);
    await page.goto("/?tour=1");
    await expect(card(page).getByText("Step 1 of 6")).toBeVisible();
    await expect(card(page).getByRole("button", { name: "Presenter notes" })).toHaveCount(0);
  });

  test("Reset demo clears this browser's sample state and restarts at stop 1", async ({ page }) => {
    await page.goto("/?tour=demo");
    await expectStop(page, 0);
    await next(page);
    await expectStop(page, 1);
    await page.evaluate(() => localStorage.setItem("racklore.demo-choice", "x"));
    await card(page).getByRole("button", { name: "Reset demo" }).click();
    await expectStop(page, 0);
    expect(await page.evaluate(() => localStorage.getItem("racklore.demo-choice"))).toBeNull();
  });
});
