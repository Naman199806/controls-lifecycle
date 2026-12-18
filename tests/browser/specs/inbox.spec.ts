import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 182: one inbox. Mock project (offline web build, synthetic alerts, notifications, review queue, changes).
 * Badge count, an item's action, mark done (one and all), filter by line, role default, daily digest preview.
 */

const PERSONA_KEY = "cl.persona.v1";

async function as(page: Page, persona: "engineer" | "maintenance" | "manager") {
  // On shift (the mock line runs 06:00 to 22:00 UTC), so nothing is held and the counts do not depend on the real clock.
  await page.clock.setFixedTime(new Date("2026-12-08T16:00:00Z"));
  await page.addInitScript(([pk, p]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona: p, home_line_id: "line-a1" }));
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [PERSONA_KEY, persona] as const);
}

const items = (page: Page) => page.getByTestId("inbox-item").filter({ visible: true });
const bell = (page: Page) => page.getByTestId("inbox-bell").filter({ visible: true });
const count = async (page: Page) => Number((await bell(page).getByTestId("inbox-count").textContent()) ?? 0);

test.use({ timezoneId: "UTC" });

test.describe("inbox @ 1440", () => {
  test("the bell count equals what the inbox lists, and each item has one action", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/alerts/inbox");
    await expect(page.getByRole("heading", { level: 1, name: "Inbox" })).toBeVisible();
    await expect(items(page).first()).toBeVisible();
    const n = await items(page).count();
    expect(n).toBeGreaterThan(2);
    // The bell counts what needs me; FYI items (reports, what changed) are listed but not counted (brief 258).
    // A folded repeat ("Filler 2 jam ×3 since ...") is one row but three items that need me.
    const repeats = 2;
    const needMe = n - (await items(page).filter({ hasText: "FYI" }).count()) + repeats;
    expect(await items(page).filter({ hasText: "×3" }).count()).toBe(1);
    expect(needMe).toBeLessThan(n + repeats);
    await expect(bell(page).getByTestId("inbox-count")).toHaveText(String(needMe));
    for (const row of await items(page).all()) await expect(row.getByRole("link")).toHaveCount(1);
  });

  test("an item's action opens its record", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/alerts/inbox");
    const row = items(page).filter({ hasText: "1756-L61/B is now Discontinued" });
    await expect(row).toHaveCount(1);
    await expect(row).toContainText("Filler line 1");
    await row.getByRole("link", { name: "Open machine" }).click();
    await expect(page).toHaveURL(/\/machines\/m-filler-2/);
  });

  test("mark done takes one item out; mark all done empties the inbox, and Done keeps them", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/alerts/inbox");
    await expect(items(page).first()).toBeVisible();
    const openTab = page.getByRole("group", { name: "Show" }).getByRole("button", { name: /^Open/ });
    const total = async () => Number(/\((\d+)\)/.exec((await openTab.textContent()) ?? "")![1]);   // items, repeats unfolded
    const n = await total();
    const before = await count(page);
    // A single, non-FYI item: done takes exactly one off the list and one off the bell.
    const one = items(page).filter({ hasNotText: /FYI|×/ }).first();
    await one.getByRole("button", { name: /^Mark done/ }).click();
    await expect.poll(total).toBe(n - 1);
    await expect(bell(page).getByTestId("inbox-count")).toHaveText(String(before - 1));

    await page.getByRole("button", { name: "Mark all done" }).click();
    await expect(page.getByText("Nothing needs your attention")).toBeVisible();
    await expect(bell(page).getByTestId("inbox-count")).toHaveCount(0);

    const doneTab = page.getByRole("group", { name: "Show" }).getByRole("button", { name: /^Done/ });
    await doneTab.click();
    await expect(doneTab).toHaveText(`Done (${n})`);
    await page.reload();
    await page.getByRole("group", { name: "Show" }).getByRole("button", { name: /^Done/ }).click();
    await expect(page.getByRole("group", { name: "Show" }).getByRole("button", { name: /^Done/ })).toHaveText(`Done (${n})`);
  });

  test("filter by line shows only that line; filter by type shows only that type", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/alerts/inbox");
    await expect(items(page).first()).toBeVisible();
    await page.getByLabel("Line", { exact: true }).selectOption({ label: "Packaging line 2" });
    await expect(items(page).first()).toBeVisible();
    for (const row of await items(page).all()) await expect(row).toContainText("Packaging line 2");

    await page.getByLabel("Line", { exact: true }).selectOption("all");
    await page.getByLabel("Type", { exact: true }).selectOption("review");
    await expect(items(page).first()).toBeVisible();
    for (const row of await items(page).all()) await expect(row).toContainText("Review");
  });

  test("each role opens on its own view, and Show everything widens it", async ({ page }) => {
    await as(page, "manager");
    await page.goto("/alerts/inbox");
    await expect(page.getByTestId("role-note")).toContainText("plant manager view");
    await expect(items(page).first()).toBeVisible();
    const managerN = await items(page).count();
    await page.getByRole("button", { name: "Show everything" }).click();
    await expect.poll(() => items(page).count()).toBeGreaterThan(managerN);
  });

  test("the daily digest preview says what an email would say and sends nothing", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/alerts/inbox");
    await expect(items(page).first()).toBeVisible();
    const n = Number(/\((\d+)\)/.exec((await page.getByRole("group", { name: "Show" }).getByRole("button", { name: /^Open/ }).textContent()) ?? "")![1]);
    await page.getByRole("link", { name: "Daily digest preview" }).click();
    await expect(page.getByTestId("digest-subject")).toHaveText(`${n} things need attention`);
    await expect(page.getByTestId("digest")).toContainText("Nothing is sent");
  });
});
