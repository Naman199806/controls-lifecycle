import { expect, test } from "@playwright/test";

/**
 * KPI check (brief 161) in mock mode: the synthetic sample line shows the plant's own KPI next to Racklore's per
 * shift. The tiles and the table render, a tile picks the KPI, clicking a shift opens its inputs and formulas, and
 * the double shift whose stop log covers only one shift carries the coverage warning. The real numbers come from
 * rules.kpi_check on the API (tests/e2e/test_kpi_check.py, docs/public-proof/kpi-check.json).
 */
const PAGE = "/lines/line-a1/kpi-check";
const visible = { visible: true } as const;

test.describe("kpi check", () => {
  test("tiles, scatter and every shift; a shift opens its inputs and formulas", async ({ page }) => {
    await page.goto(PAGE);
    await expect(page.getByRole("heading", { level: 1, name: "Does Racklore's OEE match the plant's own number?" })).toBeVisible();

    const tiles = page.getByRole("region", { name: "Shifts within 2 points, per KPI" });
    await expect(tiles.getByRole("button")).toHaveCount(4);
    // A derived ideal cycle opens on availability, the one independent KPI; then pick OEE.
    await expect(tiles.getByRole("button", { name: /Availability/ })).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator("[data-answer]").filter(visible)).toContainText("Racklore's Availability is within 2 points of the plant's own number on 7 of 10 shifts");
    await tiles.getByRole("button", { name: /OEE/ }).click();
    await expect(tiles.getByRole("button", { name: /OEE/ })).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator("[data-answer]").filter(visible)).toContainText("Racklore's OEE is within 2 points of the plant's own number on 9 of 10 shifts");
    await expect(tiles.getByRole("button", { name: /Availability/ })).toContainText("7/10");
    await expect(page.getByRole("img", { name: /OEE: plant's value against Racklore's for 10 shifts; 1 outside ±2 points/ })).toBeVisible();
    await expect(page.getByRole("region", { name: "What is independent" })).toContainText("Performance is not independent here");

    const table = page.getByRole("table", { name: "Every shift" });
    await expect(table.getByRole("row")).toHaveCount(11);   // header + 10 shifts
    await expect(table.getByRole("row", { name: /2026-12-01/ })).toContainText("Stops may be missing");

    // Pick availability: the double shift is the big miss.
    await tiles.getByRole("button", { name: /Availability/ }).click();
    await expect(page.locator("[data-answer]").filter(visible)).toContainText("Availability is within 2 points of the plant's own number on 7 of 10 shifts");
    await page.getByLabel("Misses first").check();
    await expect(table.getByRole("row").nth(1)).toContainText("2026-12-01");
    await expect(table.getByRole("row").nth(1)).toContainText("Miss");

    // Clicking a shift opens its inputs and formulas.
    await table.getByRole("button", { name: "2026-12-03" }).click();
    const detail = page.getByRole("region", { name: "Shift 2026-12-03: inputs and formulas" });
    await expect(detail).toBeVisible();
    await expect(detail).toContainText("Planned production time");
    await expect(detail).toContainText("Availability = run time / planned production time = 351.5 / 407 min");
    await expect(detail).toContainText("OEE = availability x performance x quality");
    await expect(table.getByRole("button", { name: "2026-12-03" })).toHaveAttribute("aria-expanded", "true");
  });
});
