import { expect, test, type Page } from "@playwright/test";

/**
 * Guided tour v3, "Show me Racklore" (brief 137): for investors and buyers. It starts on Home (the demo line's
 * cockpit) and follows the five demo use cases of brief 133 on the demo line, then the review queue.
 * Runs on the offline mock build; the file name ends in `demo.spec.ts` so the "mock" project picks it up.
 * It is skipped on the stack project, where the tour starts only by hand and the data differ.
 *
 * A use case whose page or demo data is missing is skipped. The last step (the five stories page) appears only
 * when /use-cases exists (brief 133): the spec asks the server, and a separate test fakes that answer.
 */

const USE_CASES = "/use-cases";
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
  await page.waitForTimeout(400);
  const w = page.viewportSize()?.width ?? 1440;
  await page.screenshot({ path: `../../docs/screenshots/137/${name}-${w}.png` });
}

test.describe("Show me Racklore tour", () => {
  test.beforeEach(({}, info) => {
    test.skip(info.project.name === "stack", "Tour runs on the mock build.");
  });

  test("?tour=1 starts on Home and walks the five use cases", async ({ page, request }) => {
    const hasUseCases = (await request.head(USE_CASES)).ok();
    const TOTAL = hasUseCases ? 8 : 7;

    await page.goto("/?tour=1");
    // Home is the demo line's cockpit; the address bar drops ?tour once the tour runs.
    await expectStep(page, 1, TOTAL, "Home: the line owner's day", /\/$/);
    await expect(page.getByRole("heading", { level: 1, name: "Home · Filler line 1" })).toBeVisible();
    const today = page.locator('main section[aria-label="Line cockpit"] section[aria-label="Do today"]');
    await expectSpotlightOn(page, today);
    await expect(card(page).getByRole("button", { name: "Back" })).toBeDisabled();
    await expect(card(page).getByRole("button", { name: "Next" })).toBeFocused();
    await expect(card(page).getByRole("button", { name: "Reset demo" })).toBeVisible();
    await shot(page, "tour-home");

    await next(page);
    await expectStep(page, 2, TOTAL, "1 · Night-shift stop, owner away", /\/machines\/mach-press\/troubleshoot$/);
    // The tour looks the demo fault up (read-only) and the answer cites the manual and the last work order.
    await expect(page.getByLabel("Fault code on the screen")).toHaveValue("E-415");
    const answer = page.locator("main .scroll-mt-4 > .space-y-4");
    await expect(answer.getByText("WO-1142").first()).toBeVisible();
    await expect(answer.getByText("CP-200 manual.pdf p.14").first()).toBeVisible();
    const lastTime = page.locator('main [data-tour="last-time"]');
    await expectSpotlightOn(page, lastTime);
    await shot(page, "tour-night-stop");

    // Arrow keys move too.
    await page.keyboard.press("ArrowLeft");
    await expectStep(page, 1, TOTAL, "Home: the line owner's day", /\/$/);
    await page.keyboard.press("ArrowRight");
    await expectStep(page, 2, TOTAL, "1 · Night-shift stop, owner away", /troubleshoot$/);

    await next(page);
    await expectStep(page, 3, TOTAL, "2 · A discontinued part, flagged early", /\/spares\?plant=plant-akron$/);
    await expect(page.locator('[aria-labelledby="spares-list-title"]')).toContainText("22F-D013N104");

    await next(page);
    await expectStep(page, 4, TOTAL, "3 · The PLC change nobody approved", /\/lines\/line-a1\/changes$/);
    await expectSpotlightOn(page, page.locator('main section[aria-label="Unapproved PLC changes"]'));
    await shot(page, "tour-unapproved-change");

    await next(page);
    await expectStep(page, 5, TOTAL, "4 · A retrofit that proves itself", /\/lines\/line-a1\/projects$/);

    await next(page);
    await expectStep(page, 6, TOTAL, "5 · New tech, senior expert retired", /\/lines\/line-a1\/hub$/);
    await expectSpotlightOn(page, page.locator('main section[aria-label="Line main"]'));

    await next(page);
    await expectStep(page, 7, TOTAL, "AI suggestions need a person", /\/review$/);

    if (hasUseCases) {
      await next(page);
      await expectStep(page, 8, TOTAL, "The five stories, with sources", /\/use-cases$/);
    }

    await card(page).getByRole("button", { name: "Finish" }).click();
    await expect(card(page)).toHaveCount(0);
    await expect(page.locator("[data-tour-spotlight]")).toHaveCount(0);
    expect(await page.evaluate(() => localStorage.getItem("racklore.tour.seen"))).toBe("1");
  });

  test("a use case whose demo data is missing is skipped, forward and back", async ({ page }) => {
    await page.goto("/?tour=1");
    await expect(card(page).getByRole("heading", { name: "Home: the line owner's day" })).toBeVisible();
    await next(page);
    await expect(card(page).getByRole("heading", { name: "1 · Night-shift stop, owner away" })).toBeVisible();
    await next(page);
    await expect(card(page).getByRole("heading", { name: "2 · A discontinued part, flagged early" })).toBeVisible();
    // As if brief 133's change-request scenario were not seeded: its cards never show on the page.
    await page.addStyleTag({ content: 'section[aria-label="Unapproved PLC changes"], section[aria-label="Change requests"] { display: none !important; }' });
    await next(page);
    await expect(card(page).getByRole("heading", { name: "4 · A retrofit that proves itself" })).toBeVisible({ timeout: 15_000 });
    await expect(card(page).getByText("Step 5 of", { exact: false })).toBeVisible();
    await expect(page).toHaveURL(/\/lines\/line-a1\/projects$/);
    await page.keyboard.press("ArrowLeft");                  // going back skips it the other way
    await expect(card(page).getByRole("heading", { name: "2 · A discontinued part, flagged early" })).toBeVisible({ timeout: 15_000 });
    await expect(page).toHaveURL(/\/spares\?plant=plant-akron$/);
  });

  test("the five-stories step joins the tour when its page exists", async ({ page }) => {
    await page.route(`**${USE_CASES}`, (route) =>
      route.request().method() === "HEAD" ? route.fulfill({ status: 200 }) : route.fallback());
    await page.goto("/?tour=1");
    await expectStep(page, 1, 8, "Home: the line owner's day", /\/$/);
    await page.keyboard.press("Escape");
    await expect(card(page)).toHaveCount(0);
  });

  test("390px: started from the dashboard button, opens on Home's cockpit as a bottom sheet", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    await page.getByRole("main").getByRole("button", { name: "Take the tour" }).click();
    await expect(card(page).getByRole("heading", { name: "Home: the line owner's day" })).toBeVisible();
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole("heading", { level: 1, name: "Home · Filler line 1" })).toBeVisible();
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
    await expect(card(page).getByRole("heading", { name: "1 · Night-shift stop, owner away" })).toBeVisible();
    await expect(page.locator("main .scroll-mt-4 > .space-y-4").getByText("WO-1142").first()).toBeVisible();
    await shot(page, "tour-night-stop");
    await page.keyboard.press("Escape");
    await expect(card(page)).toHaveCount(0);
    expect(await page.evaluate(() => localStorage.getItem("racklore.tour.seen"))).toBe("1");
  });

  test("Reset demo clears the demo's changes and reopens Home as on a first visit", async ({ page }) => {
    await page.goto("/?tour=1");
    await expect(card(page).getByRole("heading", { name: "Home: the line owner's day" })).toBeVisible();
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
    await expect(card(page).getByRole("heading", { name: "Home: the line owner's day" })).toBeVisible();
    await expect(page).toHaveURL(/\/$/);
    await card(page).getByRole("button", { name: "Exit tour" }).click();
    await expect(card(page)).toHaveCount(0);
    await expect(page.getByRole("complementary", { name: "Main" }).getByRole("button", { name: /Take the tour/ })
      .getByText("New")).toHaveCount(0);
  });
});
