import { expect, test, type Page } from "@playwright/test";

/**
 * Changeovers (brief 216), in mock mode: the log and trend per product pair, where the time goes, the SMED check, a
 * project prefilled from the pair, and a technician tapping steps on the floor, also with no signal. The sample numbers
 * are made by the server's own rules (services/api/tests/test_changeovers_routes.py).
 */
const LOG = "/lines/line-a1/changeovers";
const FLOOR = "/floor/changeover?l=line-a1";

async function noOverflow(page: Page) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
  expect(wide, "the page must not scroll sideways").toBe(false);
}

async function start(page: Page) {
  await page.getByLabel("From product").fill("500 ml");
  await page.getByLabel("To product").fill("1 L");
  await page.getByRole("button", { name: "Start changeover", exact: true }).click();
}

test.describe("changeover log and trend", () => {
  test("shows every changeover's time, the pair trend and the steps that vary most", async ({ page }) => {
    await page.goto(LOG);
    await expect(page.getByTestId("changeover-entry").first()).toContainText("min");
    await page.getByRole("group", { name: "Product pair" }).getByRole("button", { name: /500 ml → 1 L/ }).click();
    await expect(page.getByLabel("Changeover minutes over time").getByRole("listitem").first()).toContainText("min");
    await expect(page.getByTestId("step-row")).toHaveCount(5);
    await expect(page.getByTestId("step-row").filter({ hasText: "Varies most" })).toHaveCount(3);
    await expect(page.getByLabel("Weekly changeover minutes").getByRole("listitem").first()).toBeVisible();
    await expect(page.getByTestId("smed-project").first()).toContainText("Working");
  });

  test("an entry opens to its steps, and crew and notes are saved", async ({ page }) => {
    await page.goto(LOG);
    const entry = page.getByTestId("changeover-entry").first();
    await entry.getByRole("button").first().click();
    await expect(entry.getByRole("list", { name: "Steps" }).getByRole("listitem")).toHaveCount(5);
    await entry.getByLabel("Crew").fill("Crew Z");
    await entry.getByRole("button", { name: "Save crew and notes" }).click();
    await expect(page.getByTestId("changeover-entry").first()).toContainText("Crew Z");
  });

  test("starting an improvement project is prefilled from the pair", async ({ page }) => {
    await page.goto(LOG);
    await page.getByRole("button", { name: "Start an improvement project" }).click();
    const form = page.getByRole("form", { name: "New improvement project" });
    await expect(form.getByLabel("Title")).toHaveValue(/^SMED: shorten changeover /);
    await expect(form.getByLabel("Description")).toHaveValue(/Steps that vary most/);
    await form.getByLabel("Owner").fill("Sam");
    await form.getByRole("button", { name: "Create project" }).click();
    await expect(page.getByRole("link", { name: "Open the project" })).toBeVisible();
  });

  for (const [name, size] of [["phone", { width: 390, height: 844 }], ["tablet", { width: 820, height: 1180 }]] as const) {
    test(`fits a ${name}`, async ({ page }) => {
      await page.setViewportSize(size);
      await page.goto(LOG);
      await expect(page.getByTestId("changeover-entry").first()).toBeVisible();
      await noOverflow(page);
    });
  }
});

test.describe("changeover on the floor", () => {
  for (const [name, size] of [["phone", { width: 390, height: 844 }], ["tablet", { width: 820, height: 1180 }]] as const) {
    test(`a technician taps steps as done on a ${name}`, async ({ page }) => {
      await page.setViewportSize(size);
      await page.goto(FLOOR);
      await start(page);
      const steps = page.getByTestId("changeover-step");
      await expect(steps).toHaveCount(5);
      for (const s of await steps.all()) expect((await s.boundingBox())!.height).toBeGreaterThanOrEqual(48);
      await steps.first().click();
      await expect(steps.first()).toHaveAttribute("aria-pressed", "true");
      await expect(page.getByTestId("changeover-run")).toContainText("1 of 5 steps done");
      await expect(page.getByTestId("changeover-sync")).toContainText("All taps sent");
      await page.reload();
      await expect(page.getByTestId("changeover-step").first()).toHaveAttribute("aria-pressed", "true");
      await noOverflow(page);
      await page.getByRole("button", { name: /Finish changeover/ }).click();
      await expect(page.getByTestId("changeover-run")).toHaveCount(0);
    });
  }

  test("taps made with no signal wait on the phone and are sent later", async ({ page, context }) => {
    await page.goto(FLOOR);
    await expect(page.getByRole("button", { name: "Start changeover", exact: true })).toBeVisible();
    await context.setOffline(true);
    await start(page);
    await page.getByTestId("changeover-step").first().click();
    await expect(page.getByTestId("changeover-sync")).toContainText("2 waiting to send");
    await expect(page.getByTestId("changeover-run")).toContainText("1 of 5 steps done");
    await context.setOffline(false);
    await expect(page.getByTestId("changeover-sync")).toContainText("All taps sent");
    await expect(page.getByTestId("changeover-run")).toContainText("1 of 5 steps done");
  });

  test("the floor home leads to the changeover screen", async ({ page }) => {
    await page.goto("/floor");
    await page.getByTestId("floor-changeover-tile").click();
    await page.getByTestId("changeover-choose").getByRole("listitem").getByRole("link").first().click();   // not "Back to floor home", which renders before the lines load
    await expect(page.getByRole("heading", { level: 1, name: /Changeover/ })).toBeVisible();
  });
});
