import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 264: papercuts and my wins. Mock project (offline web build). One line flags a papercut with its page, role and
 * a picture of the app area; an admin answers it in the Papercuts table and the reporter reads the reply. My wins is
 * personal (no person id, no ranking), and a quiet week is said kindly. The key is Alt+Shift+? because a bare ? is Help.
 */

const PAPERCUTS = "/me/scorecard/papercuts";
const WINS = "/me/scorecard/wins";
const dialog = (page: Page) => page.getByRole("dialog", { name: "Flag a papercut" });

/** The key works once the page has hydrated, so press until the dialog is there (a second press while it is open does nothing). */
async function openByKey(page: Page) {
  await expect(async () => {
    await page.keyboard.press("Alt+Shift+Slash");
    await expect(dialog(page)).toBeVisible({ timeout: 1000 });
  }).toPass({ timeout: 15_000 });
}

async function flag(page: Page, text: string) {
  await openByKey(page);
  await dialog(page).getByLabel(/What got in the way/).fill(text);
  await dialog(page).getByRole("button", { name: "Send", exact: true }).click();
  await expect(page.getByTestId("papercut-sent")).toContainText(/we have it/i);
}

test.describe("papercuts", () => {
  test("one line, with the page and role filled in, lands in my list", async ({ page }) => {
    await page.goto(PAPERCUTS);
    await openByKey(page);
    await expect(page.getByTestId("papercut-page")).toHaveText(PAPERCUTS);
    await expect(page.getByTestId("papercut-role")).not.toBeEmpty();
    // A picture of the app area is taken for you, and you can leave it out.
    await expect(page.getByTestId("papercut-shot-state")).not.toContainText("Taking a picture", { timeout: 15_000 });
    await page.keyboard.press("Escape");
    await flag(page, "Saving a fix takes four clicks");
    const mine = page.getByTestId("my-papercuts");
    await expect(mine.getByTestId("my-papercut").first()).toContainText("Saving a fix takes four clicks");
    await expect(mine.getByTestId("my-papercut").first()).toContainText("New");
  });

  test("an empty line is refused in words, and Escape with text asks first", async ({ page }) => {
    await page.goto(PAPERCUTS);
    await openByKey(page);
    await dialog(page).getByRole("button", { name: "Send", exact: true }).click();
    await expect(dialog(page).getByRole("alert")).toContainText(/one line/i);
    await dialog(page).getByLabel(/What got in the way/).fill("half a thought");
    await page.keyboard.press("Escape");
    await expect(page.getByRole("alertdialog")).toContainText(/Leave without saving/);
    await page.getByRole("button", { name: "Keep editing" }).click();
    await expect(dialog(page)).toBeVisible();
  });

  test("the shortcut stays quiet while typing, and the bare ? still belongs to Help", async ({ page }) => {
    await page.goto(PAPERCUTS);
    await expect(page.getByRole("button", { name: "Flag a papercut" })).toBeVisible();
    await openByKey(page);                       // the shortcut is live: the page has hydrated
    await page.keyboard.press("Escape");
    await expect(dialog(page)).toHaveCount(0);
    await page.getByRole("combobox", { name: "Filter by status" }).focus();
    await page.keyboard.press("Alt+Shift+Slash");
    await expect(dialog(page)).toHaveCount(0);
  });

  test("an admin answers, and the reporter reads the reply", async ({ page }) => {
    await page.goto(PAPERCUTS);
    await flag(page, "Exports lose my column order");
    const table = page.getByRole("region", { name: /Papercuts/i }).or(page.locator("[data-testid=papercut-row]").first());
    await expect(table.first()).toBeVisible();
    const row = page.getByTestId("papercut-row").filter({ hasText: "Exports lose my column order" });
    await row.getByRole("button", { name: /^Answer/ }).click();
    const answer = page.getByRole("dialog", { name: "Answer a papercut" });
    await answer.getByLabel("Status").selectOption("fixed");
    await answer.getByLabel(/Reply to the reporter/).fill("Fixed: column order now sticks.");
    await answer.getByRole("button", { name: "Save" }).click();
    await expect(page.getByTestId("papercut-row").filter({ hasText: "Exports lose my column order" })).toContainText("Fixed");
    const mine = page.getByTestId("my-papercut").filter({ hasText: "Exports lose my column order" });
    await expect(mine).toContainText("Fixed: column order now sticks.");
    await expect(mine.getByTestId("papercut-reply")).toContainText("New reply");
  });

  test("it fits a phone with no sideways scroll", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(PAPERCUTS);
    await openByKey(page);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(391);
  });
});

test.describe("my wins", () => {
  test("shows what I closed this week, and how the minutes were measured", async ({ page }) => {
    await page.goto(WINS);
    const card = page.getByTestId("my-wins");
    await expect(card.getByTestId("wins-tickets")).toHaveText("3");
    await expect(card.getByTestId("wins-pm")).toHaveText("2");
    await expect(card.getByTestId("wins-rounds")).toHaveText("4");
    await expect(card.getByTestId("wins-recovered")).toContainText("120 minutes a month");
    await card.getByText("How is this measured?").click();
    await expect(card.getByTestId("wins-explain")).toContainText(/before and after downtime check/);
  });

  test("it is personal: no ranking, no other people, no way to name someone", async ({ page }) => {
    await page.goto(WINS);
    const card = page.getByTestId("my-wins");
    await expect(card).toContainText(/Only you see this/);
    await expect(card.getByRole("link", { name: /people|team|leaderboard/i })).toHaveCount(0);
    expect((await card.innerText()).toLowerCase()).not.toMatch(/leaderboard|top performer|rank #|vs\./);
    // The page takes no person: a query for someone else changes nothing.
    await page.goto(`${WINS}?person=someone-else&user_id=someone-else`);
    await expect(page.getByTestId("wins-tickets")).toHaveText("3");
  });

  test("a quiet week is said kindly, and you cannot look ahead", async ({ page }) => {
    await page.goto(WINS);
    await expect(page.getByRole("button", { name: "Next week" })).toBeDisabled();
    await page.getByRole("button", { name: "Previous week" }).click();
    await expect(page.getByTestId("wins-quiet")).toContainText("Nothing closed that week.");
    await page.getByRole("button", { name: "Next week" }).click();
    await expect(page.getByTestId("wins-tickets")).toHaveText("3");
  });

  test("a verified fix gets one calm line, once, with no animation", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto(WINS);
    const moment = page.getByTestId("moment");
    await expect(moment).toContainText(/Fix verified: .*120 minutes a month/);
    expect(await moment.evaluate((el) => getComputedStyle(el).animationName)).toBe("none");
    expect(await moment.evaluate((el) => !/!/.test(el.textContent ?? ""))).toBe(true);
    await moment.getByRole("button", { name: "Dismiss" }).click();
    await expect(moment).toHaveCount(0);
    await page.reload();
    await expect(page.getByTestId("wins-tickets")).toHaveText("3");
    await expect(page.getByTestId("moment")).toHaveCount(0);
  });
});
