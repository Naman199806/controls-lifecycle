import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

/**
 * Brief 250: tables that work like a tool. Mock project (offline web build, synthetic data).
 * Filter chips, column reorder, the CSV matching the view, the announced result count, and the phone card with
 * an expand control; the ticket list keeps its checkboxes and cursor on top of the same table.
 */
const PERSONA_KEY = "cl.persona.v1";
async function as(page: Page) {
  await page.addInitScript(([pk]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona: "engineer", home_line_id: "line-a1" }));
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [PERSONA_KEY] as const);
}
const t = (page: Page) => page.getByTestId("dt-machines");
const rows = (page: Page) => t(page).getByTestId("dt-row");

test("machines: a filter becomes a chip, the chip removes it, and the result count is announced", async ({ page }) => {
  await as(page);
  await page.goto("/machines");
  await expect(rows(page).first()).toBeVisible();
  const total = await rows(page).count();
  await t(page).getByRole("button", { name: /^Filters/ }).click();
  const line = t(page).getByLabel("Filter Line");
  const options = await line.locator("option").allTextContents();
  await line.selectOption({ label: options[1] });
  const chip = t(page).getByTestId("dt-chips").getByRole("button");
  await expect(chip).toHaveCount(1);
  await expect(chip).toContainText(`Line: ${options[1]}`);
  await expect(t(page).getByTestId("dt-announce")).toContainText("shown");
  await chip.click();
  await expect(t(page).getByTestId("dt-chips")).toHaveCount(0);
  await expect(rows(page)).toHaveCount(total);
});

test("machines: the column chooser reorders columns and the CSV follows the order shown", async ({ page }) => {
  await as(page);
  await page.goto("/machines");
  await expect(rows(page).first()).toBeVisible();
  await t(page).getByText("Columns", { exact: true }).click();
  await t(page).getByRole("button", { name: "Move Line up" }).click();
  // The selection column (brief 261) has no header text and is not exported.
  const heads = (await t(page).getByRole("columnheader").allInnerTexts()).filter((h) => h.trim() !== "");
  const [dl] = await Promise.all([page.waitForEvent("download"), t(page).getByRole("button", { name: "Export CSV" }).click()]);
  const first = readFileSync(await dl.path(), "utf8").replace(/^﻿/, "").split("\r\n")[0].split(",");
  expect(first.map((h) => h.trim())).toEqual(heads.map((h) => h.replace(/[↑↓]/g, "").trim()));
  await page.reload();
  await expect(rows(page).first()).toBeVisible();
  const again = (await t(page).getByRole("columnheader").allInnerTexts()).filter((h) => h.trim() !== "");
  expect(again.map((h) => h.replace(/[↑↓]/g, "").trim())).toEqual(heads.map((h) => h.replace(/[↑↓]/g, "").trim()));
});

test.describe("phone @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });
  test("a card shows three fields; the expand control shows the rest; no sideways scroll", async ({ page }) => {
    await as(page);
    await page.goto("/review");
    const table = page.getByTestId("dt-review-queue");
    const card = table.getByTestId("dt-card").first();
    await expect(card).toBeVisible();
    expect(await card.locator("dt").count()).toBeLessThanOrEqual(2);
    const expand = card.getByTestId("dt-card-expand");
    if (await expand.count()) {
      await expect(expand).toHaveAttribute("aria-expanded", "false");
      await expand.click();
      await expect(expand).toHaveAttribute("aria-expanded", "true");
      await expect(card.getByTestId("dt-card-more")).toBeVisible();
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  });
});

test("tickets: rows are the shared table; checkbox, cursor and counts keep working", async ({ page }) => {
  await as(page);
  await page.goto("/tickets");
  const rs = page.getByTestId("ticket-row");
  await expect(rs.first()).toBeVisible();
  await expect(page.getByRole("table", { name: "Tickets" })).toBeVisible();
  await page.getByRole("checkbox", { name: /^Select #/ }).first().check();
  await expect(page.getByTestId("selected-count")).toHaveText("1");
  await page.getByRole("checkbox", { name: "Select all shown" }).check();
  expect(Number(await page.getByTestId("selected-count").innerText())).toBe(await rs.count());
});

test("machines: a view is saved under a name, survives a reload, and brings the filter back", async ({ page }) => {
  await as(page);
  await page.goto("/machines");
  await expect(rows(page).first()).toBeVisible();
  const total = await rows(page).count();
  await t(page).getByRole("button", { name: /^Filters/ }).click();
  const line = t(page).getByLabel("Filter Line");
  const options = await line.locator("option").allTextContents();
  await line.selectOption({ label: options[1] });
  const filtered = await rows(page).count();
  await t(page).getByTestId("dt-views").locator("summary").click();
  await t(page).getByLabel("Name of this view").fill("One line");
  await t(page).getByRole("button", { name: "Save view" }).click();
  await t(page).getByRole("button", { name: "Clear filters" }).first().click();
  await expect(rows(page)).toHaveCount(total);
  await page.reload();
  await t(page).getByTestId("dt-views").locator("summary").click();
  await t(page).getByRole("list", { name: "Saved views" }).getByRole("button", { name: "One line", exact: true }).click();
  await expect(rows(page)).toHaveCount(filtered);
});

test("people: a row opens to its reports, in the same table", async ({ page }) => {
  await page.goto("/team");
  const people = page.getByTestId("person-row");
  await expect(people).toHaveCount(3);
  await page.getByRole("button", { name: "Show reports of Maria Santos" }).click();
  await expect(people).toHaveCount(5);
  await expect(page.getByRole("table", { name: "People" })).toBeVisible();
});
