import { expect, test, type Page } from "@playwright/test";

/**
 * Maintenance by usage (brief 217) in mock mode: a plan due every N run hours / cycles / parts / days, the forecast,
 * a suggestion where the meter says "check this", hand readings where there is no signal, the due list on the
 * maintenance home, and the phone. The rules run on the API: packages/rules/tests/test_usage_meters.py and
 * tests/e2e/test_usage_pm.py.
 */
const FILLER = "/machines/mach-filler/pm";
const panel = (page: Page) => page.locator("[data-usage-panel]").filter({ visible: true });

async function asMaintenance(page: Page) {
  await page.addInitScript(() => {
    window.localStorage.setItem("cl.persona.v1", JSON.stringify({ persona: "maintenance", home_line_id: "line-a1" }));
  });
}

test.describe("usage PM", () => {
  test("the machine shows what is due, the forecast and the meters", async ({ page }) => {
    await page.goto(FILLER);
    const plan = panel(page).locator('[data-usage-plan="Grease the filler drive"]');
    await expect(plan).toContainText("Due soon");
    await expect(plan).toContainText("455 of 500 run hours");
    await expect(plan.locator("[data-forecast]")).toHaveText("due in about 3 days at the current rate");
    await expect(panel(page).locator('[data-meter="run_hours"]')).toContainText("From signal");
  });

  test("set up a plan: it needs an interval, then it is listed", async ({ page }) => {
    await page.goto(FILLER);
    const p = panel(page);
    await p.getByText("New usage plan").click();
    await p.getByLabel("Title").fill("Change the gear oil");
    await p.getByLabel("Your name").fill("Mia");
    await p.getByRole("button", { name: "Add plan" }).click();
    await expect(p.getByRole("alert")).toContainText("every how many");
    await p.getByLabel("Every run hours").fill("2000");
    await p.getByLabel("Every days").fill("180");
    await p.getByRole("button", { name: "Add plan" }).click();
    const added = p.locator('[data-usage-plan="Change the gear oil"]');
    await expect(added).toContainText("0 of 2,000 run hours");
    await expect(added).toContainText("due in about 180 days by the calendar");
    await added.getByRole("button", { name: "Retire Change the gear oil" }).click();
    await expect(added).toHaveCount(0);
  });

  test("a flagged meter only suggests the ticket", async ({ page }) => {
    await page.goto("/machines/mach-press/pm");
    const plan = panel(page).locator('[data-usage-plan="Check press die wear"]');
    await expect(plan.locator("[data-check-this]")).toContainText("Check this");
    await plan.getByRole("button", { name: "Create PM ticket" }).click();
    await expect(plan.getByRole("link", { name: "PM ticket #1042" })).toBeVisible();
  });

  test("hand readings where there is no signal; a lower one needs the reset tick", async ({ page }) => {
    await page.goto("/machines/mach-robot/pm");
    const meter = panel(page).locator('[data-meter="run_hours"]');
    await expect(meter).toContainText("Entered by hand");
    await meter.getByLabel("Run hours reading").fill("1200");
    await meter.getByRole("button", { name: "Save reading" }).click();
    await expect(meter).toContainText("Last: 1,200");
    await meter.getByLabel("Run hours reading").fill("10");
    await meter.getByRole("button", { name: "Save reading" }).click();
    await expect(panel(page)).toContainText("lower than the last one");
  });

  test("the maintenance home lists what is due, with the forecast, and links to the machine", async ({ page }) => {
    await asMaintenance(page);
    await page.goto("/");
    const due = page.getByRole("region", { name: "PM due by usage" });
    await expect(due.getByRole("listitem")).toHaveCount(2);
    await expect(due.getByRole("listitem").first()).toContainText("Check press die wear · Cap press");
    await expect(due.getByRole("listitem").nth(1)).toContainText("due in about 3 days at the current rate");
    await due.getByRole("link", { name: /Grease the filler drive/ }).click();
    await expect(page).toHaveURL(/\/machines\/mach-filler\/pm$/);
  });
});

test.describe("usage PM on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("the panel and the home list fit the screen", async ({ page }) => {
    await asMaintenance(page);
    for (const path of [FILLER, "/"]) {
      await page.goto(path);
      await expect(page.getByText("due in about 3 days at the current rate").filter({ visible: true }).first()).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
    }
  });
});
