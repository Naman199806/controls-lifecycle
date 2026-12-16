import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 222: ticket fields that suggest. Mock project (offline web build, synthetic tickets). Every picker by mouse and by
 * keyboard, the empty state, creating a label with and without the right, reserving a part from the panel, and a 390px phone.
 */
const PERSONA_KEY = "cl.persona.v1";

async function open(page: Page, ticket = "seed-2", persona = "engineer") {
  await page.addInitScript(([pk, persona]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona, home_line_id: "line-a1" }));
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [PERSONA_KEY, persona] as const);
  await page.goto(`/tickets/${ticket}`);
  await expect(side(page)).toBeVisible();
}

const side = (page: Page) => page.getByRole("complementary", { name: "Ticket details" });
const box = (page: Page, name: string) => side(page).getByRole("combobox", { name, exact: true });
// Scoped to the open list: native <select> options on the page have the same role.
const options = (page: Page) => page.getByRole("listbox").getByRole("option");
const option = (page: Page, name: RegExp) => page.getByRole("listbox").getByRole("option", { name });
const list = (page: Page, name: string) => side(page).getByRole("list", { name, exact: true });

/** Type, then Enter picks the first match. */
async function byKeyboard(page: Page, name: string, text: string, first: RegExp) {
  await box(page, name).focus();
  await page.keyboard.type(text);
  await expect(options(page).first()).toHaveAccessibleName(first);
  await page.keyboard.press("Enter");
}

test.describe("ticket pickers", () => {
  test("labels: suggestions before typing, Escape closes, pick by mouse, create by keyboard", async ({ page }) => {
    await open(page);
    await box(page, "Add a label").click();
    await expect(option(page, /^recurring 1 ticket/)).toBeVisible();
    await expect(options(page)).not.toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect(page.getByRole("listbox")).toHaveCount(0);
    await box(page, "Add a label").click();
    await option(page, /^recurring/).click();
    await expect(list(page, "Labels")).toContainText("recurring");
    await byKeyboard(page, "Add a label", "torque", /^Create label 'torque'/);
    await expect(list(page, "Labels")).toContainText("torque");
  });

  test("a role without the right cannot create a label", async ({ page }) => {
    await open(page, "seed-2", "quality");
    await box(page, "Add a label").fill("torque");
    await expect(option(page, /cannot create labels/)).toBeDisabled();
    await expect(option(page, /^Create label/)).toHaveCount(0);
  });

  test("linked ticket and stop: by number with the keyboard, by mouse, and nothing found", async ({ page }) => {
    await open(page);
    await byKeyboard(page, "Link a ticket", "#1001", /^#1001 /);
    await expect(list(page, "Linked").getByRole("link", { name: /#1001/ })).toHaveAttribute("href", "/tickets/seed-1");
    await box(page, "Link a ticket").fill("zzzz");
    await expect(page.getByText("No ticket matches.")).toBeVisible();
    await page.keyboard.press("Escape");
    await box(page, "Link a stop or alarm").click();
    await option(page, /F-401/).click();
    await expect(list(page, "Linked")).toContainText("F-401");
    await byKeyboard(page, "Link a stop or alarm", "jam", /Jam at infeed/);
    await expect(list(page, "Linked")).toContainText("Jam at infeed");
  });

  test("team: the routed suggestion is first and says why; assignees show open load", async ({ page }) => {
    await open(page);
    await box(page, "Team").click();
    await expect(options(page).first()).toHaveAccessibleName(/^Controls .*Controls — rule:/);
    await page.keyboard.press("Escape");
    await byKeyboard(page, "Team", "Maint", /^Maintenance/);
    await expect(side(page).getByTestId("team")).toHaveText("Maintenance");
    await box(page, "Add assignee").click();
    await expect(options(page).first()).toContainText(/\d+ open/);
    await options(page).first().click();
    await side(page).getByRole("button", { name: "Remove assignee Sam Okafor" }).click();
    await expect(list(page, "Assignees")).not.toContainText("Sam Okafor");
  });

  test("project: this line's open projects, added from the panel", async ({ page }) => {
    await open(page);
    await byKeyboard(page, "Add to project", "Guard", /^Guard door fixture/);
    await expect(list(page, "Projects")).toContainText("Guard door fixture");
    await expect(list(page, "Projects")).toContainText("To do");
  });

  test("machine: search and pick, then the empty state", async ({ page }) => {
    await open(page);
    await box(page, "Machine").click();
    await option(page, /^Cap press/).click();
    await expect(side(page).getByTestId("place")).toContainText("Cap press");
    await box(page, "Machine").fill("nothing like this");
    await expect(page.getByText("No machine matches.")).toBeVisible();
  });

  test("parts: stock is plain, reserve and release from the panel", async ({ page }) => {
    await open(page);
    await box(page, "Reserve a part").click();
    await expect(option(page, /1756-L61\/B.*On this machine.*1 on hand/)).toBeVisible();
    await expect(option(page, /1756-IB16\/A.*Used on Cap press.*Out of stock/)).toBeVisible();
    await option(page, /1756-L61\/B/).click();
    await side(page).getByRole("button", { name: "Reserve", exact: true }).click();
    await expect(list(page, "Reserved parts")).toContainText("1 × 1756-L61/B");
    await box(page, "Reserve a part").click();
    await expect(option(page, /1756-L61\/B.*Out of stock/)).toBeVisible();
    await page.keyboard.press("Escape");
    await side(page).getByRole("button", { name: "Release 1756-L61/B" }).click();
    await expect(list(page, "Reserved parts")).toHaveCount(0);
  });

  test("phone 390px: 44px rows and nothing scrolls sideways", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page);
    await box(page, "Add a label").click();
    const row = await options(page).first().boundingBox();
    expect(row!.height).toBeGreaterThanOrEqual(44);
    await option(page, /^recurring/).click();
    await expect(list(page, "Labels")).toContainText("recurring");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  });
});
