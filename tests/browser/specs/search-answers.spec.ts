import { expect, test, type Page } from "@playwright/test";
import { openSearch } from "./open-search";

/**
 * Brief 263: search finds the answer. A typo still finds the machine, a fault code shows its last 3 fixes and the line
 * book page, a part number shows stock and where it is used, and recent and pinned searches come back. Mock project
 * (offline web build, synthetic data). Desktop and phone (390). Brief 255's actions keep working beside it.
 */
const results = (page: Page) => page.getByRole("listbox", { name: "Search results" });

/** Four written fixes of E-101 (the demo machine's fault code), the way a closed ticket leaves them. */
const SEED = JSON.stringify(Object.fromEntries([1, 2, 3, 4].map((n) => [`seed-t-${n}`, {
  ticket_id: `seed-t-${n}`, answered: "fixed", cause: "Chafed motor cable", fix_text: `Replaced motor cable, visit ${n}`, parts: ["2090-CPWM7DF"], minutes: 30, skipped: false,
  meta: { id: `seed-fx-${n}`, ticket_id: `seed-t-${n}`, ticket_number: 900 + n, title: "Servo overcurrent", rule: "machine_code", why: "", machine_id: "mach-press",
    model: null, fault_code: "E-101", alarm_text: null, cause: "Chafed motor cable", fix_text: `Replaced motor cable, visit ${n}`, parts: ["2090-CPWM7DF"], minutes: 30,
    fixed_by: "Maria Gomez", fixed_at: `2026-0${n}-01T08:00:00.000Z`, href: `/tickets/seed-t-${n}` },
}])));

for (const [name, size] of [["desktop", { width: 1280, height: 800 }], ["phone 390", { width: 390, height: 844 }]] as const) {
  test.describe(name, () => {
    test.use({ viewport: size });

    test("a typo and an abbreviation still find the machine", async ({ page }) => {
      await page.goto("/");
      const box = await openSearch(page);
      await box.fill("fillr plc");
      await expect(results(page).getByRole("option", { name: /Filler PLC cell/ }).first()).toBeVisible();
      await box.fill("capp prees");
      await expect(results(page).getByRole("option", { name: /Cap press/ }).first()).toBeVisible();
      await box.fill("zzzzqx");
      await expect(page.getByText("Nothing matches")).toBeVisible();
    });

    test("a fault code shows its last 3 fixes and the line book page", async ({ page }) => {
      await page.addInitScript((seed) => { if (!window.localStorage.getItem("cl.fault-fix.v1")) window.localStorage.setItem("cl.fault-fix.v1", seed); }, SEED);
      await page.goto("/");
      const box = await openSearch(page);
      await box.fill("e101");
      const answer = results(page).getByRole("group", { name: /E-101/ });
      await expect(answer).toBeVisible();
      const rows = answer.getByRole("option");
      await expect(rows).toHaveCount(4);
      await expect(rows.nth(0)).toContainText("Maria Gomez: Replaced motor cable, visit 4");
      await expect(rows.nth(2)).toContainText("visit 2");
      await expect(answer.getByText("visit 1")).toHaveCount(0);
      await rows.last().click();
      await expect(page).toHaveURL(/\/machines\/[^/]+\/book$/);
    });

    test("a part number shows stock and where it is used", async ({ page }) => {
      await page.goto("/");
      const box = await openSearch(page);
      await box.fill("1756-L61");
      const answer = results(page).getByRole("group", { name: /1756-L61.*stock, where used, alternates/ });
      await expect(answer).toBeVisible();
      await expect(answer.getByRole("option", { name: /in stock at/ }).first()).toBeVisible();
      await expect(answer.getByRole("option", { name: /Used on/ }).first()).toBeVisible();
      await expect(answer.getByRole("option", { name: /No alternates on file/ })).toBeVisible();
    });

    test("recent and pinned searches come back", async ({ page }) => {
      await page.goto("/");
      let box = await openSearch(page);
      await box.fill("cap press");
      await results(page).getByRole("option", { name: /Cap press/ }).first().click();
      await expect(page).toHaveURL(/\/machines\//);
      box = await openSearch(page);
      await expect(results(page).getByText("Recent searches")).toBeVisible();
      await results(page).getByRole("option", { name: /cap press/ }).first().click();   // puts the words back
      await expect(box).toHaveValue("cap press");
      await page.getByRole("button", { name: "Pin this search" }).click();
      await page.keyboard.press("Escape");
      await page.reload();
      box = await openSearch(page);
      await expect(results(page).getByText("Pinned searches")).toBeVisible();
      await expect(results(page).getByRole("option", { name: /cap press/ }).first()).toContainText("Pinned search");
      await page.getByRole("button", { name: "Unpin search cap press" }).click();
      await expect(results(page).getByText("Pinned searches")).toHaveCount(0);
    });
  });
}

test("brief 255's palette actions still work next to the answers", async ({ page }) => {
  await page.goto("/machines/mach-press");
  const box = await openSearch(page);
  await expect(results(page).getByText("Here", { exact: true })).toBeVisible();
  await box.fill("ticket belt slipping");
  await expect(results(page).getByRole("option").first()).toContainText("New ticket: belt slipping");
  await box.fill("?");
  await expect(results(page).getByText("Shortcuts", { exact: true })).toBeVisible();
});
