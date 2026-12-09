import { expect, test, type Page } from "@playwright/test";

/**
 * Guided demo tour v2 (brief 82): one story on the demo line, from the top downtime loss to the fix.
 * Runs on the offline mock build; the file name ends in `demo.spec.ts` so the "mock" project picks it up.
 * It is skipped on the stack project, where the tour starts only by hand and the data differ.
 *
 * Step 8 (proposal with payback) appears only when /lines/line-a1/proposals exists (brief 78). The spec
 * asks the server whether it does, and a separate test fakes that answer to check the feature detection.
 */

const PROPOSALS = "/lines/line-a1/proposals";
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

test.describe("guided demo tour", () => {
  test.beforeEach(({}, info) => {
    test.skip(info.project.name === "stack", "Tour runs on the mock build.");
  });

  test("?tour=1 tells one story: top loss -> capper -> fault -> drift -> spare -> review -> report", async ({ page, request }) => {
    const hasProposals = (await request.head(PROPOSALS)).ok();
    const TOTAL = hasProposals ? 8 : 7;

    await page.goto("/?tour=1");
    await expectStep(page, 1, TOTAL, "Line KPIs and the top loss", /\/lines\/line-a1\/kpis$/);
    const topLoss = page.locator('main section:has(> ol > li a[href$="#risk"])');
    await expect(topLoss.locator("li").first()).toContainText("Cap press");
    await expect(topLoss.locator("li").first()).toContainText("Cap jam");
    await expectSpotlightOn(page, topLoss);
    await expect(card(page).getByRole("button", { name: "Back" })).toBeDisabled();
    await expect(card(page).getByRole("button", { name: "Next" })).toBeFocused();

    await next(page);
    await expectStep(page, 2, TOTAL, "The machine behind the loss", /\/machines\/mach-press$/);
    await expect(page.getByRole("heading", { level: 1, name: "Cap press" })).toBeVisible();
    await expectSpotlightOn(page, page.locator("#risk"));

    // Arrow keys move too.
    await page.keyboard.press("ArrowRight");
    await expectStep(page, 3, TOTAL, "Fault code, manual page, last time", /\/machines\/mach-press\/troubleshoot$/);
    // The tour looks the demo fault up (read-only) and the answer cites the manual and the last work order.
    await expect(page.getByLabel("Fault code on the screen")).toHaveValue("E-415");
    const answer = page.locator("main .scroll-mt-4 > .space-y-4");
    await expect(answer.getByText("Last time this happened")).toBeVisible();
    await expect(answer.getByText("WO-1142").first()).toBeVisible();
    await expect(answer.getByText("CP-200 manual.pdf p.14").first()).toBeVisible();
    await expect(answer.getByText("22F-D013N104").first()).toBeVisible();
    const lastTime = page.locator('main [data-tour="last-time"]');
    await expect(lastTime).toContainText("Last time this happened");
    await expectSpotlightOn(page, lastTime);
    await page.keyboard.press("ArrowLeft");
    await expectStep(page, 2, TOTAL, "The machine behind the loss", /\/machines\/mach-press$/);
    await page.keyboard.press("ArrowRight");
    await expectStep(page, 3, TOTAL, "Fault code, manual page, last time", /troubleshoot$/);
    await expect(answer.getByText("WO-1142").first()).toBeVisible();

    await next(page);
    await expectStep(page, 4, TOTAL, "Cap torque drifting", /\/machines\/mach-press\/process$/);
    const flags = page.locator('main section[aria-labelledby^="flags-"]');
    await expect(flags).toContainText("Nelson");
    await expect(page.getByRole("main")).toContainText("Cap torque");
    await expectSpotlightOn(page, flags);

    await next(page);
    await expectStep(page, 5, TOTAL, "The part the fix needs", /\/spares\?plant=plant-akron$/);
    await expect(page.locator('[aria-labelledby="spares-list-title"]')).toContainText("22F-D013N104");

    await next(page);
    await expectStep(page, 6, TOTAL, "AI suggestions need a person", /\/review$/);
    await expectSpotlightOn(page, page.locator('article[aria-label*=" proposal "]').filter({ hasText: "AI suggestion · needs review" }).first());

    await next(page);
    await expectStep(page, 7, TOTAL, "Share a report", /\/reports\/plant\/plant-akron$/);

    if (hasProposals) {
      await next(page);
      await expectStep(page, 8, TOTAL, "The fix, with payback", /\/lines\/line-a1\/proposals$/);
    }

    await card(page).getByRole("button", { name: "Finish" }).click();
    await expect(card(page)).toHaveCount(0);
    await expect(page.locator("[data-tour-spotlight]")).toHaveCount(0);
    expect(await page.evaluate(() => localStorage.getItem("racklore.tour.seen"))).toBe("1");
  });

  test("the proposal step joins the tour when its page exists", async ({ page }) => {
    await page.route(`**${PROPOSALS}`, (route) =>
      route.request().method() === "HEAD" ? route.fulfill({ status: 200 }) : route.fallback());
    await page.goto("/?tour=1");
    await expectStep(page, 1, 8, "Line KPIs and the top loss", /\/lines\/line-a1\/kpis$/);
    await page.keyboard.press("Escape");
    await expect(card(page)).toHaveCount(0);
  });

  test("390px: bottom sheet, started from the dashboard button, Escape exits", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    await page.getByRole("main").getByRole("button", { name: "Take the tour" }).click();
    await expect(card(page).getByRole("heading", { name: "Line KPIs and the top loss" })).toBeVisible();
    await expect(page).toHaveURL(/\/lines\/line-a1\/kpis$/);
    const box = await card(page).boundingBox();
    expect(box).not.toBeNull();
    expect(Math.round(box!.x)).toBe(0);
    expect(Math.round(box!.width)).toBe(390);
    expect(Math.round(box!.y + box!.height)).toBe(844);
    // Tap targets stay at least 40px on phones.
    for (const name of ["Back", "Next", "Exit tour"]) {
      const b = await card(page).getByRole("button", { name }).boundingBox();
      expect(b!.height).toBeGreaterThanOrEqual(40);
    }
    // The troubleshoot lookup works on a phone too.
    await next(page);
    await next(page);
    await expect(card(page).getByRole("heading", { name: "Fault code, manual page, last time" })).toBeVisible();
    await expect(page.locator("main .scroll-mt-4 > .space-y-4").getByText("WO-1142").first()).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(card(page)).toHaveCount(0);
    expect(await page.evaluate(() => localStorage.getItem("racklore.tour.seen"))).toBe("1");
  });

  test("sidebar entry starts the tour from any page and Exit stops it", async ({ page }) => {
    await page.goto("/plants");
    const entry = page.getByRole("complementary", { name: "Main" }).getByRole("button", { name: /Take the tour/ });
    await expect(entry.getByText("New")).toHaveCount(1);
    await entry.click();
    await expect(card(page).getByRole("heading", { name: "Line KPIs and the top loss" })).toBeVisible();
    await card(page).getByRole("button", { name: "Exit tour" }).click();
    await expect(card(page)).toHaveCount(0);
    await expect(entry.getByText("New")).toHaveCount(0);
  });
});
