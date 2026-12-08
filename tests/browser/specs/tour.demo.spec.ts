import { expect, test, type Page } from "@playwright/test";

/**
 * Guided demo tour (brief 60), end to end on the offline mock build. The file name ends in
 * `demo.spec.ts` so the "mock" project picks it up; it is skipped on the stack project, where the tour
 * starts only by hand and the IDs differ.
 */

const TOTAL = 8;
const card = (page: Page) => page.getByRole("dialog").filter({ has: page.getByText(/^Step \d+ of \d+$/) });

async function expectStep(page: Page, n: number, title: string, url: RegExp) {
  await expect(page).toHaveURL(url);
  const c = card(page);
  await expect(c.getByText(`Step ${n} of ${TOTAL}`, { exact: true })).toBeVisible();
  await expect(c.getByRole("heading", { name: title })).toBeVisible();
  // Live region announces the step for screen readers once its page is ready.
  await expect(page.locator("[aria-live=polite]").filter({ hasText: `Tour, Step ${n} of ${TOTAL}: ${title}.` })).toHaveCount(1);
}

test.describe("guided demo tour", () => {
  test.beforeEach(({}, info) => {
    test.skip(info.project.name === "stack", "Tour runs on the mock build.");
  });

  test("?tour=1 walks dashboard -> device -> review -> report -> walkdown and remembers it was seen", async ({ page }) => {
    await page.goto("/?tour=1");
    await expectStep(page, 1, "Risk at a glance", /\/\?tour=1$/);
    const spot = page.locator("[data-tour-spotlight]");
    await expect(spot).toBeVisible();
    const tiles = await page.locator('[data-tour="risk-tiles"]').boundingBox();
    const ring = await spot.boundingBox();
    expect(tiles && ring && Math.abs(ring.x - (tiles.x - 6)) < 2 && Math.abs(ring.width - (tiles.width + 12)) < 2).toBeTruthy();
    await expect(card(page).getByRole("button", { name: "Back" })).toBeDisabled();
    await expect(card(page).getByRole("button", { name: "Next" })).toBeFocused();

    await card(page).getByRole("button", { name: "Next" }).click();
    await expectStep(page, 2, "The riskiest part first", /\/\?tour=1$/);
    const topRisk = await page.locator('[data-tour="top-risk"] a[href^="/devices/"]').first().getAttribute("href");
    expect(topRisk).toMatch(/^\/devices\//);

    // Arrow keys move too; the device pages are the top-risk device.
    await page.keyboard.press("ArrowRight");
    await expectStep(page, 3, "Lifecycle with its source", new RegExp(`${topRisk!.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\?tab=lifecycle$`));
    await expect(page.getByRole("tab", { name: /Lifecycle/ })).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("ArrowLeft");
    await expectStep(page, 2, "The riskiest part first", /:\d+\/$/);
    await page.keyboard.press("ArrowRight");
    await expectStep(page, 3, "Lifecycle with its source", /tab=lifecycle$/);

    await card(page).getByRole("button", { name: "Next" }).click();
    await expectStep(page, 4, "Rule verdict, cited", /tab=replacement$/);
    await card(page).getByRole("button", { name: "Next" }).click();
    await expectStep(page, 5, "Migration plan", /tab=migration$/);
    await card(page).getByRole("button", { name: "Next" }).click();
    await expectStep(page, 6, "AI suggestions need a person", /\/review$/);
    // The spotlight sits on the AI proposal (labelled "AI suggestion · needs review"), not on a fallback.
    const proposal = page.locator('article[aria-label*=" proposal "]').filter({ hasText: "AI suggestion · needs review" }).first();
    await expect.poll(async () => {
      const [a, b] = [await proposal.boundingBox(), await spot.boundingBox()];
      return !!a && !!b && Math.abs(b.y - (a.y - 6)) < 2 && Math.abs(b.height - (a.height + 12)) < 2;
    }).toBe(true);
    await card(page).getByRole("button", { name: "Next" }).click();
    await expectStep(page, 7, "Share a risk report", /\/reports\/plant\/plant-akron$/);
    await card(page).getByRole("button", { name: "Next" }).click();
    await expectStep(page, 8, "Walkdown on a phone", /\/walkdown\?machine=mach-filler$/);

    await card(page).getByRole("button", { name: "Finish" }).click();
    await expect(card(page)).toHaveCount(0);
    await expect(spot).toHaveCount(0);
    expect(await page.evaluate(() => localStorage.getItem("racklore.tour.seen"))).toBe("1");
  });

  test("390px: bottom sheet, started from the dashboard button, Escape exits", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/");
    await page.getByRole("main").getByRole("button", { name: "Take the tour" }).click();
    await expectStep(page, 1, "Risk at a glance", /\/$/);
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
    await page.keyboard.press("Escape");
    await expect(card(page)).toHaveCount(0);
    expect(await page.evaluate(() => localStorage.getItem("racklore.tour.seen"))).toBe("1");
  });

  test("sidebar entry starts the tour from any page and Exit stops it", async ({ page }) => {
    await page.goto("/plants");
    const entry = page.getByRole("complementary", { name: "Main" }).getByRole("button", { name: /Take the tour/ });
    await expect(entry.getByText("New")).toHaveCount(1);
    await entry.click();
    await expectStep(page, 1, "Risk at a glance", /\/$/);
    await card(page).getByRole("button", { name: "Exit tour" }).click();
    await expect(card(page)).toHaveCount(0);
    await expect(entry.getByText("New")).toHaveCount(0);
  });
});
