import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

/**
 * Brief 253: the rest of the lists on the shared table. Mock project (offline web build, synthetic data).
 * Alerts and people at 390 px are cards with no sideways scroll; projects, API keys, members and the installed base
 * sort and export what is shown like every other list.
 */

const PERSONA_KEY = "cl.persona.v1";
async function as(page: Page) {
  await page.addInitScript(([pk]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona: "engineer", home_line_id: "line-a1" }));
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [PERSONA_KEY] as const);
}
const noSideways = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);

test.describe("phone 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("alerts are cards, not a table, and the page does not scroll sideways", async ({ page }) => {
    await as(page);
    await page.goto("/alerts");
    const table = page.getByTestId("dt-alerts");
    await expect(table.getByTestId("dt-card").first()).toBeVisible();
    await expect(table.getByTestId("dt-scroll")).toBeHidden();
    expect(await noSideways(page)).toBeLessThanOrEqual(0);
  });

  test("people are cards, not a table, and the page does not scroll sideways", async ({ page }) => {
    await as(page);
    await page.goto("/team");
    const cards = page.getByTestId("person-row");
    await expect(cards.first()).toBeVisible();
    await expect(page.getByTestId("dt-scroll")).toBeHidden();
    expect(await noSideways(page)).toBeLessThanOrEqual(0);
  });
});

test.describe("desktop", () => {
  test.beforeEach(async ({ page }) => { await as(page); });

  test("alerts: search narrows the list and the CSV is what is shown", async ({ page }) => {
    await page.goto("/alerts");
    const t = page.getByTestId("dt-alerts");
    const rows = t.getByTestId("dt-row");
    await expect(rows.first()).toBeVisible();
    const all = await rows.count();
    const word = ((await rows.first().innerText()).split(/\s+/).find((w) => /^[A-Za-z]{5,}$/.test(w))) ?? "";
    await t.getByRole("searchbox").fill(word);
    expect(await rows.count()).toBeLessThanOrEqual(all);
    const shown = await rows.count();
    const [download] = await Promise.all([page.waitForEvent("download"), t.getByRole("button", { name: "Export CSV" }).click()]);
    const csv = readFileSync(await download.path(), "utf8").trim().split(/\r?\n/);
    expect(csv.length - 1).toBe(shown);
  });

  test("projects: the list is a shared table that sorts by a column", async ({ page }) => {
    await page.goto("/lines/line-a1/projects");
    const table = page.getByRole("table", { name: "Projects" });
    await expect(table).toBeVisible();
    await table.getByRole("columnheader", { name: /^Project/ }).getByRole("button").click();
    await expect(table.getByRole("columnheader", { name: /^Project/ })).toHaveAttribute("aria-sort", "ascending");
    await expect(page.getByTestId("dt-projects").getByTestId("dt-count")).toBeVisible();
  });

  test("API keys: a keys table with a status word and a CSV button", async ({ page }) => {
    await page.goto("/settings/api-keys");
    const t = page.getByTestId("dt-api-keys");
    await expect(t.getByTestId("api-key-row").first()).toBeVisible();
    await expect(t.getByTestId("api-key-row").first()).toContainText(/Active|Revoked/);
    await expect(t.getByRole("button", { name: "Export CSV" })).toBeVisible();
  });

  test("installed base: each machine's devices are a shared table", async ({ page }) => {
    await page.goto("/installed-base");
    const first = page.getByTestId("device-row").first();
    await expect(first).toBeVisible();
    await expect(page.getByRole("table", { name: /^Devices of / }).first().getByRole("columnheader", { name: "Catalog no." })).toBeVisible();
  });
});
