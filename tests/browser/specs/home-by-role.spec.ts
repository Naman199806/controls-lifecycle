import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 173: one Home per role. Mock project (offline web build). Each role sees its three cards, each card ends in one
 * action; switching role swaps Home in place (no reload); the sidebar order follows the role and no item disappears.
 */

const ROLE_KEY = "rl.role.v1";
const PERSONA_KEY = "cl.persona.v1";

async function as(page: Page, role: string | null) {
  await page.addInitScript(([rk, role, pk]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona: "engineer", home_line_id: "line-a1" }));
    if (role) window.localStorage.setItem(rk, role);
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [ROLE_KEY, role, PERSONA_KEY] as const);
}

const cards = (page: Page) => page.locator("[data-role-card]");

async function expectCards(page: Page, keys: string[]) {
  await expect(cards(page)).toHaveCount(3);
  expect(await cards(page).evaluateAll((els) => els.map((e) => e.getAttribute("data-role-card")))).toEqual(keys);
  // each card ends in exactly one action
  for (let i = 0; i < 3; i++) await expect(cards(page).nth(i).locator("[data-role-action]")).toHaveCount(1);
}

test.describe("home by role @ 1440", () => {
  test("plant manager: downtime this week, the line to look at, pilot status", async ({ page }) => {
    await as(page, "manager");
    await page.goto("/");
    await expect(page.locator("[data-role-home=manager]")).toBeVisible();
    await expectCards(page, ["downtime", "look-at", "pilot"]);
    await expect(cards(page).nth(0)).toContainText("Downtime this week");
    await expect(cards(page).nth(0).locator("[data-role-action]")).toHaveText("See every line");
    await expect(cards(page).nth(1).locator("[data-role-action]")).toHaveText("Open the line story");
    await expect(cards(page).nth(2)).toContainText("Pilot status");
  });

  test("maintenance: open stops, repeat faults, spares at risk", async ({ page }) => {
    await as(page, "maintenance");
    await page.goto("/");
    await expect(page.locator("[data-role-home=maintenance]")).toBeVisible();
    await expectCards(page, ["stops", "repeats", "spares"]);
    await expect(cards(page).nth(0)).toContainText("Open stops");
    await expect(cards(page).nth(0)).toContainText("unassigned");
    await expect(cards(page).nth(0).locator("[data-role-action]")).toHaveText(/Open the stop|See incidents/);
    await expect(cards(page).nth(1)).toContainText("Repeat faults");
    await expect(cards(page).nth(2)).toContainText("Spares at risk");
  });

  test("line owner: minutes lost, biggest loss with its fix, open stops", async ({ page }) => {
    await as(page, "line-owner");
    await page.goto("/");
    await expect(page.locator("[data-role-home=line-owner]")).toBeVisible();
    await expectCards(page, ["lost", "biggest", "stops"]);
    await expect(cards(page).nth(0)).toContainText("Minutes lost");
    await expect(cards(page).nth(1).locator("[data-role-action]")).toHaveText("See the fix");
    await expect(cards(page).nth(2)).toContainText("Open stops");
  });

  test("switching role changes Home without a reload; the choice is remembered", async ({ page }) => {
    await as(page, "manager");
    await page.goto("/");
    await expectCards(page, ["downtime", "look-at", "pilot"]);
    await page.evaluate(() => { (window as unknown as { __same?: boolean }).__same = true; });
    await page.getByRole("radio", { name: "Maintenance" }).click();
    await expectCards(page, ["stops", "repeats", "spares"]);
    await expect(page.locator("[data-role-home=maintenance]")).toBeVisible();
    expect(await page.evaluate(() => (window as unknown as { __same?: boolean }).__same)).toBe(true);   // same document: no reload
    await page.getByRole("radio", { name: "Line owner" }).click();
    await expectCards(page, ["lost", "biggest", "stops"]);
    await page.reload();
    await expectCards(page, ["lost", "biggest", "stops"]);
  });

  test("first visit: a card asks for the role, and picking it opens that Home", async ({ page }) => {
    await as(page, null);
    await page.goto("/");
    await expect(page.locator("[data-role-card-picker]")).toBeVisible();
    await page.locator("[data-role-pick=maintenance]").click();
    await expectCards(page, ["stops", "repeats", "spares"]);
    await expect(page.locator("[data-role-card-picker]")).toHaveCount(0);
  });

  test("the sidebar follows the role and no item disappears", async ({ page }) => {
    const nav = page.getByRole("navigation", { name: "Primary" });
    const sections = async () => (await nav.locator("button[aria-expanded]").allInnerTexts()).map((t) => t.split("\n")[0].trim());
    await as(page, "maintenance");
    await page.goto("/");
    await expect(page.locator("[data-role-home]")).toBeVisible();
    const maint = await sections();
    expect(maint[0]).toMatch(/^maintenance/i);
    await page.getByRole("radio", { name: "Plant manager" }).click();
    await expect.poll(async () => (await sections())[0]).toMatch(/^improve/i);
    expect([...(await sections())].sort()).toEqual([...maint].sort());
  });
});
