import { expect, test, type Page } from "@playwright/test";
import { paint } from "./settle";

/**
 * The first-day tour (brief 176, was "Show me Racklore" of brief 137): at most six steps from Home to Review. It is
 * skippable, never blocks a click, and the sidebar entry reopens it from any page.
 * Runs on the offline mock build; the file name ends in `demo.spec.ts` so the "mock" project picks it up.
 * It is skipped on the stack project, where the tour starts only by hand and the data differ.
 */

const TOTAL = 6;
const SHOTS = process.env.TOUR_SHOTS === "1";
const card = (page: Page) => page.getByRole("dialog").filter({ has: page.getByText(/^Step \d+ of \d+$/) });
const next = (page: Page) => card(page).getByRole("button", { name: "Next" }).click();

async function expectStep(page: Page, n: number, total: number, title: string, url: RegExp) {
  await expect(page).toHaveURL(url);
  const c = card(page);
  await expect(c.getByText(`Step ${n} of ${total}`, { exact: true })).toBeVisible();
  await expect(c.getByRole("heading", { name: title })).toBeVisible();
  await expect(page.locator("[aria-live=polite]").filter({ hasText: `Tour, Step ${n} of ${total}: ${title}.` })).toHaveCount(1);
}

/** The spotlight ring sits on `target` (6px padding), not on a fallback. */
async function expectSpotlightOn(page: Page, target: ReturnType<Page["locator"]>) {
  const spot = page.locator("[data-tour-spotlight]");
  await expect(spot).toBeVisible();
  await expect.poll(async () => {
    const [a, b] = [await target.boundingBox(), await spot.boundingBox()];
    return !!a && !!b && Math.abs(b.x - (a.x - 6)) < 2 && Math.abs(b.width - (a.width + 12)) < 2;
  }).toBe(true);
}

async function shot(page: Page, name: string) {
  if (!SHOTS) return;
  await paint(page);
  const w = page.viewportSize()?.width ?? 1440;
  await page.screenshot({ path: `../../docs/screenshots/176/${name}-${w}.png` });
}

test.describe("First-day tour", () => {
  test.beforeEach(({}, info) => {
    test.skip(info.project.name === "stack", "Tour runs on the mock build.");
  });

  test("?tour=1 starts on Home and walks six steps to Review", async ({ page }) => {
    await page.goto("/?tour=1");
    await expectStep(page, 1, TOTAL, "Home: your first day", /\/$/);
    await expect(page.getByRole("heading", { level: 1, name: "Home · Filler line 1" })).toBeVisible();
    await expectSpotlightOn(page, page.locator('main section[aria-label="Line cockpit"]'));
    await expect(card(page).getByRole("button", { name: "Back" })).toBeDisabled();
    await expect(card(page).getByRole("button", { name: "Next" })).toBeFocused();
    await shot(page, "tour-home");

    await next(page);
    await expectStep(page, 2, TOTAL, "Add data: where files go in", /\/add-data$/);
    // Arrow keys move too.
    await page.keyboard.press("ArrowLeft");
    await expectStep(page, 1, TOTAL, "Home: your first day", /\/$/);
    await page.keyboard.press("ArrowRight");
    await expectStep(page, 2, TOTAL, "Add data: where files go in", /\/add-data$/);

    await next(page);
    await expectStep(page, 3, TOTAL, "Stops: where a stop is worked", /\/incidents$/);
    await next(page);
    await expectStep(page, 4, TOTAL, "Spares: flagged before they fail", /\/spares$/);
    await next(page);
    await expectStep(page, 5, TOTAL, "Results: minutes recovered", /\/settings\/plan$/);
    await next(page);
    await expectStep(page, 6, TOTAL, "AI suggestions need a person", /\/review$/);

    await card(page).getByRole("button", { name: "Finish" }).click();
    await expect(card(page)).toHaveCount(0);
    await expect(page.locator("[data-tour-spotlight]")).toHaveCount(0);
    expect(await page.evaluate(() => localStorage.getItem("racklore.tour.seen"))).toBe("1");
  });

  test("it never blocks a click: the highlight and the page under it take clicks", async ({ page }) => {
    await page.goto("/?tour=1");
    await expectStep(page, 1, TOTAL, "Home: your first day", /\/$/);
    const spot = page.locator("[data-tour-spotlight]");
    await expect(spot).toBeVisible();
    await expect(spot).toHaveCSS("pointer-events", "none");
    await expect(card(page)).toHaveAttribute("aria-modal", "false");
    // The element under the middle of the highlight is the page, not the overlay.
    const underneath = await page.evaluate(() => {
      const r = document.querySelector("[data-tour-spotlight]")!.getBoundingClientRect();
      // A point inside the highlight that the step card does not cover (the card may sit over a tall highlight).
      const c = document.querySelector("[data-tour-card]")!.getBoundingClientRect();
      const x = r.left + Math.min(r.width / 2, 24), y = r.top + Math.min(r.height / 2, 24);
      const inCard = x >= c.left && x <= c.right && y >= c.top && y <= c.bottom;
      const el = document.elementFromPoint(inCard ? r.right - 24 : x, y);
      return !!el && !el.closest("[data-tour-spotlight],[data-tour-card]");
    });
    expect(underneath).toBe(true);
  });

  test("390px: started from the dashboard button, opens on Home as a bottom sheet", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    await page.getByRole("main").getByRole("button", { name: "Take the tour" }).click();
    await expect(card(page).getByRole("heading", { name: "Home: your first day" })).toBeVisible();
    await expect(page).toHaveURL(/\/$/);
    const box = await card(page).boundingBox();
    expect(box).not.toBeNull();
    expect(Math.round(box!.x)).toBe(0);
    expect(Math.round(box!.width)).toBe(390);
    expect(Math.round(box!.y + box!.height)).toBe(844);
    // Tap targets stay at least 40px on phones.
    for (const name of ["Back", "Next", "Exit tour", "Reset demo"]) {
      const b = await card(page).getByRole("button", { name }).boundingBox();
      expect(b!.height).toBeGreaterThanOrEqual(40);
    }
    await shot(page, "tour-home");
    await next(page);
    await expect(card(page).getByRole("heading", { name: "Add data: where files go in" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(card(page)).toHaveCount(0);
    expect(await page.evaluate(() => localStorage.getItem("racklore.tour.seen"))).toBe("1");
  });

  test("Reset demo clears the demo's changes and reopens Home as on a first visit", async ({ page }) => {
    await page.goto("/?tour=1");
    await expect(card(page).getByRole("heading", { name: "Home: your first day" })).toBeVisible();
    await page.evaluate(() => { localStorage.setItem("cl.mock-plants.v2", "{}"); localStorage.setItem("keep.me", "1"); });
    await card(page).getByRole("button", { name: "Reset demo" }).click();
    await expect(page).toHaveURL(/\/$/);
    await expect(card(page)).toHaveCount(0);
    // A first visit: no persona chosen (the dashboard, with the tour offered again), foreign keys untouched.
    await expect(page.getByRole("main").getByRole("button", { name: "Take the tour" })).toBeVisible();
    const left = await page.evaluate(() => ({
      persona: localStorage.getItem("cl.persona.v1"), plants: localStorage.getItem("cl.mock-plants.v2"),
      seen: localStorage.getItem("racklore.tour.seen"), keep: localStorage.getItem("keep.me"),
    }));
    expect(left).toEqual({ persona: null, plants: null, seen: null, keep: "1" });
  });

  test("sidebar entry starts the tour from any page and Exit stops it", async ({ page }) => {
    await page.goto("/plants");
    const entry = page.getByRole("complementary", { name: "Main" }).getByRole("button", { name: /Take the tour/ });
    await expect(entry.getByText("New")).toHaveCount(1);
    await entry.click();
    await expect(card(page).getByRole("heading", { name: "Home: your first day" })).toBeVisible();
    await expect(page).toHaveURL(/\/$/);
    await card(page).getByRole("button", { name: "Exit tour" }).click();
    await expect(card(page)).toHaveCount(0);
    await expect(page.getByRole("complementary", { name: "Main" }).getByRole("button", { name: /Take the tour/ })
      .getByText("New")).toHaveCount(0);
  });
});
