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

/** Brief 369: our live number beside the plant's, on the synthetic sample: verdict, causes, stops to walk to, a note. */
test.describe("live against theirs", () => {
  test("shifts side by side, what is left unexplained, and a note that changes no number", async ({ page }) => {
    await page.goto(PAGE);
    await page.getByRole("link", { name: "Live against theirs" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Does our live OEE match the plant's? If not, why?" })).toBeVisible();
    await expect(page.locator("[data-answer]").filter(visible)).toContainText("1 of 3 shifts are inside the agreed limits. Outside: 1. Not compared: 1.");
    await expect(page.getByRole("main").getByText("Sample data")).toBeVisible();

    const largest = page.getByRole("region", { name: "Largest unexplained stops" });
    await expect(largest.getByRole("listitem").first()).toContainText("Infeed jam");
    await expect(largest.getByRole("listitem").first()).toContainText("No stop here");

    // The shift outside the limits is open: both numbers, their sources, the causes and the rest.
    const good = page.locator('[data-metric="good"]').filter(visible).first();
    await expect(good).toContainText("Their export: sample-counts.csv row 2");
    await expect(good).toContainText("Live connection · Sample PLC");
    await expect(good).toContainText("Another shift start");
    await expect(good).toContainText("Not explained");
    await expect(good).toContainText("Over the limit of 10");

    const oee = await page.locator('[data-metric="oee"]').filter(visible).first().innerText();
    await page.getByText("Note why a difference is right or wrong").filter(visible).first().click();
    await page.getByLabel("Reason").filter(visible).fill("Their sheet was filled in the next morning.");
    await page.getByLabel("Your name").filter(visible).fill("Sample supervisor");
    await page.getByRole("button", { name: "Save the note" }).click();
    await expect(page.getByText("Their sheet was filled in the next morning.")).toBeVisible();
    expect(await page.locator('[data-metric="oee"]').filter(visible).first().innerText()).toBe(oee);
  });

  test("does it add up: one machine and one shift, at three widths in both languages", async ({ page }) => {
    for (const [lang, title, check, start] of [["en", "Does it add up?", "Check", "Counter at the start"],
      ["es", "¿Cuadra la cuenta?", "Comprobar", "Contador al inicio"]]) {
      await page.addInitScript((l) => window.localStorage.setItem("rl.locale", l), lang);
      for (const width of [390, 768, 1440]) {
        await page.setViewportSize({ width, height: 900 });
        await page.goto(`${PAGE}?view=live`);
        const card = page.getByRole("region", { name: title }).filter(visible);
        await card.getByRole("combobox").nth(1).selectOption({ index: 1 });   // the shift with time not read
        await card.getByRole("button", { name: check }).click();
        await expect(card.getByRole("status")).toContainText("804");
        await expect(card.getByText(start)).toBeVisible();
        await expect(card.locator("[data-parts-not-read]")).toContainText("40");       // brief 383: kept, not missing
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
        if (process.env.SCREENSHOTS !== "1") continue;
        await card.scrollIntoViewIfNeeded();
        await card.screenshot({ path: `../../docs/pictures/379/adds-up-${lang}-${width}.png` });
      }
    }
  });

  test("in Spanish", async ({ page }) => {
    await page.addInitScript(() => window.localStorage.setItem("rl.locale", "es"));
    await page.goto(`${PAGE}?view=live`);
    await expect(page.getByRole("heading", { level: 1, name: "¿Coincide nuestro OEE en vivo con el de la planta? Si no, ¿por qué?" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Paros más largos sin explicar" })).toBeVisible();
  });
});
