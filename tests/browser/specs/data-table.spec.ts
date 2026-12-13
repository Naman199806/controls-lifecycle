import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

/**
 * Brief 181: one table that behaves the same everywhere. Mock project (offline web build, synthetic data).
 * For each adopted list (machines, spares, line open stops, review queue): sort, filter, CSV of what is shown,
 * keyboard rows, and cards (3 columns, no sideways scroll) on a phone.
 */

const PERSONA_KEY = "cl.persona.v1";
const LISTS = [
  { name: "machines", url: "/machines", table: "dt-machines", sortHeader: "Machine", noun: "machines" },
  { name: "spares", url: "/spares?plant=plant-akron", table: "dt-spares", sortHeader: "Part", noun: "parts" },
  { name: "line open stops", url: "/lines/line-a1", table: "dt-line-open-stops", sortHeader: "Stop", noun: "open stops" },
  { name: "review queue", url: "/review", table: "dt-review-queue", sortHeader: "Proposal", noun: "proposals" },
] as const;

async function as(page: Page) {
  await page.addInitScript(([pk]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona: "engineer", home_line_id: "line-a1" }));
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [PERSONA_KEY] as const);
}
const table = (page: Page, id: string) => page.getByTestId(id);
const rowsOf = (page: Page, id: string) => table(page, id).getByTestId("dt-row");
const count = (page: Page, id: string) => table(page, id).getByTestId("dt-count");
const word = (text: string) => text.split(/\s+/).find((w) => /^[A-Za-z0-9-]{4,}$/.test(w)) ?? "";

for (const list of LISTS) {
  test.describe(`${list.name} @ 1440`, () => {
    test.beforeEach(async ({ page }) => {
      await as(page);
      await page.goto(list.url);
      await expect(rowsOf(page, list.table).first()).toBeVisible();
    });

    test("sorts by a column, both ways, and remembers it", async ({ page }) => {
      const head = () => table(page, list.table).getByRole("columnheader").filter({ hasText: list.sortHeader }).first();
      await head().getByRole("button").click();
      await expect(head()).toHaveAttribute("aria-sort", "ascending");
      const first = (await rowsOf(page, list.table).first().innerText()).trim();
      await head().getByRole("button").click();
      await expect(head()).toHaveAttribute("aria-sort", "descending");
      if ((await rowsOf(page, list.table).count()) > 1) {
        expect((await rowsOf(page, list.table).first().innerText()).trim()).not.toBe(first);
      }
      await page.reload();
      await expect(head()).toHaveAttribute("aria-sort", "descending");
    });

    test("filters with the search box, says '<shown> of <all>', and clears", async ({ page }) => {
      const total = await rowsOf(page, list.table).count();
      expect(total).toBeGreaterThan(0);
      const box = table(page, list.table).getByRole("searchbox");
      await box.fill(word(await rowsOf(page, list.table).last().innerText()));
      await expect(count(page, list.table)).toContainText(list.noun.replace(/s$/, ""));
      expect(await rowsOf(page, list.table).count()).toBeLessThanOrEqual(total);
      await box.fill("zzzz-no-such-thing");
      await expect(table(page, list.table).getByText("Nothing matches")).toBeVisible();
      await table(page, list.table).getByRole("button", { name: "Clear filters" }).first().click();
      await expect(rowsOf(page, list.table)).toHaveCount(total);
    });

    test("exports a CSV of exactly the rows shown", async ({ page }) => {
      await table(page, list.table).getByRole("searchbox").fill(word(await rowsOf(page, list.table).first().innerText()));
      await expect(count(page, list.table).getByRole("button", { name: "Clear filters" })).toBeVisible();
      const shown = await rowsOf(page, list.table).count();
      const [dl] = await Promise.all([page.waitForEvent("download"), table(page, list.table).getByRole("button", { name: "Export CSV" }).click()]);
      expect(dl.suggestedFilename()).toMatch(/\.csv$/);
      const lines = readFileSync(await dl.path(), "utf8").replace(/^﻿/, "").trim().split("\r\n");
      expect(lines.length - 1, lines.join(" // ")).toBe(shown);
    });

    test("arrow keys move between rows", async ({ page }) => {
      const rows = rowsOf(page, list.table);
      test.skip((await rows.count()) < 2, "needs two rows");
      await rows.first().focus();
      await page.keyboard.press("ArrowDown");
      await expect(rows.nth(1)).toBeFocused();
      await page.keyboard.press("ArrowUp");
      await expect(rows.first()).toBeFocused();
    });
  });

  test.describe(`${list.name} @ phone`, () => {
    test.use({ viewport: { width: 390, height: 844 } });
    test("rows are cards with three columns and the page does not scroll sideways", async ({ page }) => {
      await as(page);
      await page.goto(list.url);
      const cards = table(page, list.table).getByTestId("dt-card");
      await expect(cards.first()).toBeVisible();
      await expect(table(page, list.table).getByTestId("dt-scroll")).toBeHidden();
      // the title plus at most two labelled values = three columns
      expect(await cards.first().locator("dt").count()).toBeLessThanOrEqual(2);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    });
  });
}

test("machines: column filter, column chooser and density are remembered", async ({ page }) => {
  await as(page);
  await page.goto("/machines");
  const t = table(page, "dt-machines");
  await expect(rowsOf(page, "dt-machines").first()).toBeVisible();
  await t.getByRole("button", { name: /^Filters/ }).click();
  const line = t.getByLabel("Filter Line");
  const options = await line.locator("option").allTextContents();
  await line.selectOption({ label: options[1] });
  const filtered = await rowsOf(page, "dt-machines").count();
  await t.getByText("Columns", { exact: true }).click();
  await t.getByRole("checkbox", { name: "Plant" }).uncheck();
  await t.getByRole("button", { name: "Compact" }).click();
  await page.reload();
  await expect(rowsOf(page, "dt-machines")).toHaveCount(filtered);
  await expect(t.getByRole("columnheader", { name: "Plant" })).toHaveCount(0);
  await expect(t.getByRole("button", { name: "Compact" })).toHaveAttribute("aria-pressed", "true");
});

test("machines: clicking a row opens the machine", async ({ page }) => {
  await as(page);
  await page.goto("/machines");
  await rowsOf(page, "dt-machines").first().locator("td").nth(1).click();
  await expect(page).toHaveURL(/\/machines\/[^/]+$/);
});

test("spares: numbers are right-aligned with units in the header", async ({ page }) => {
  await as(page);
  await page.goto("/spares?plant=plant-akron");
  const t = table(page, "dt-spares");
  await expect(t.getByRole("columnheader", { name: /Shortfall \(units\)/ })).toBeVisible();
  const cell = rowsOf(page, "dt-spares").first().locator("td").nth(3);
  expect(await cell.evaluate((el) => getComputedStyle(el).textAlign)).toBe("right");
});
