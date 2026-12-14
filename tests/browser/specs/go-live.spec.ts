import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 207: first plant live in a day. Mock project (offline web build, sample plant in sessionStorage).
 * The checklist walks from an empty plant to all ten items green with the sample simulator, every status says what is
 * missing and has one button, simulated data is labelled, the first numbers are "not yet trusted", the rehearsal report
 * is labelled simulated, the day-one timeline prints, pilot health flags a quiet pilot, and 390px has no sideways scroll.
 */

const TENANT_KEY = "cl.active-tenant.v1";
const PERSONA_KEY = "cl.persona.v1";
const ACME = "0193a000-0000-7000-8000-00000000acme";

async function seeded(page: Page) {
  await page.addInitScript(([tk, pk, tenant]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona: "manager", home_line_id: "line-a1" }));
    window.localStorage.setItem(tk, tenant);
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [TENANT_KEY, PERSONA_KEY, ACME] as const);
}

const item = (page: Page, key: string) => page.locator(`[data-item="${key}"]`);

async function simulate(page: Page, upTo: number) {
  for (let n = 1; n <= upTo; n++) {
    await page.getByRole("button", { name: "Simulate next step" }).click();
    await expect(page.getByText(`${n} of 10`, { exact: true })).toBeVisible();
  }
}

test.describe("checklist @ 1440", () => {
  test("an empty plant shows ten open items, each with what is missing and one button to go there", async ({ page }) => {
    await seeded(page);
    await page.goto("/go-live");
    await expect(page.getByRole("heading", { level: 1, name: "Go live" })).toBeVisible();
    await expect(page.getByText("0 of 10", { exact: true })).toBeVisible();
    await expect(page.locator("[data-item]")).toHaveCount(10);
    for (const key of ["plant_shifts", "first_line", "machine_records", "team_owners", "data_connected", "shift_of_data", "first_downtime", "first_ticket", "line_book", "people_invited"]) {
      const row = item(page, key);
      await expect(row).toBeVisible();
      await expect(row.getByText("Missing:")).toBeVisible();
      await expect(row.getByRole("link")).toHaveCount(1);
    }
    await expect(item(page, "plant_shifts").getByRole("link")).toHaveAttribute("href", "/lines");
    await expect(item(page, "people_invited").getByRole("link")).toHaveAttribute("href", "/settings/team");
    await expect(page.getByText("Sample data", { exact: true }).first()).toBeVisible();
  });

  test("following the checklist with the simulator turns every item green, and says it is a rehearsal, not live", async ({ page }) => {
    await seeded(page);
    await page.goto("/go-live");
    await simulate(page, 2);
    await expect(item(page, "plant_shifts")).toHaveAttribute("data-status", "done");
    await expect(item(page, "first_line")).toHaveAttribute("data-status", "done");
    // once the line exists the buttons point at it
    await expect(item(page, "data_connected").getByRole("link")).toHaveAttribute("href", "/lines/l-sample/data");
    await simulate2(page, 3, 10);
    await expect(page.locator('[data-item][data-status="done"]')).toHaveCount(10);
    await expect(page.getByTestId("rehearsal-only")).toContainText("rehearsal");
    await expect(page.getByText("Rehearsal only", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Simulate next step" })).toBeDisabled();
    // simulated evidence is labelled on the items it touches
    for (const key of ["data_connected", "shift_of_data", "first_downtime"]) await expect(item(page, key).getByText("Simulated", { exact: true })).toBeVisible();
    await expect(item(page, "first_ticket").getByText("Simulated", { exact: true })).toHaveCount(0);
  });

  test("the first downtime number is shown as 'first shift, not yet trusted'", async ({ page }) => {
    await seeded(page);
    await page.goto("/go-live");
    await simulate(page, 7);
    await expect(page.getByTestId("trust-note")).toContainText("First shift, not yet trusted");
    await expect(page.getByTestId("trust-note")).toContainText("5 shifts");
    await expect(page.getByText("74 min", { exact: false }).first()).toBeVisible();
  });

  test("start over empties the sample plant again", async ({ page }) => {
    await seeded(page);
    await page.goto("/go-live");
    await simulate(page, 3);
    await page.getByRole("button", { name: "Start over" }).click();
    await expect(page.getByText("0 of 10", { exact: true })).toBeVisible();
  });
});

async function simulate2(page: Page, from: number, to: number) {
  for (let n = from; n <= to; n++) {
    await page.getByRole("button", { name: "Simulate next step" }).click();
    await expect(page.getByText(`${n} of 10`, { exact: true })).toBeVisible();
  }
}

test.describe("rehearsal report @ 1440", () => {
  test("no report until one is run; then the simulated report names its stations and says it is not validation", async ({ page }) => {
    await seeded(page);
    await page.goto("/go-live");
    const card = page.getByRole("region", { name: "Rehearsal" });
    await expect(card).toContainText("No rehearsal has been run for this plant yet");
    await card.getByRole("button", { name: "Run the rehearsal (sample)" }).click();
    await expect(card.getByRole("note")).toContainText("SIMULATED TEST");
    await expect(card.getByRole("note")).toContainText("not validation on a real plant");
    await expect(card.getByTestId("rehearsal-summary")).toContainText("3 of 4 checks passed");
    await expect(card.getByText("Simulated", { exact: true }).first()).toBeVisible();
    const stations = card.getByRole("list", { name: "Stations" });
    for (const s of ["Depalletiser", "Filler", "Capper", "Labeller"]) await expect(stations).toContainText(s);
    await expect(stations).toContainText("Labeller.Speed was not mapped");
    // it stays for the plant
    await page.reload();
    await expect(page.getByRole("region", { name: "Rehearsal" }).getByTestId("rehearsal-summary")).toBeVisible();
  });
});

test.describe("day-one timeline", () => {
  test("four parts in order, each with tasks that link to the pages that do them", async ({ page }) => {
    await seeded(page);
    await page.goto("/go-live/timeline");
    await expect(page.getByRole("heading", { level: 1, name: "Day-one timeline" })).toBeVisible();
    const blocks = page.locator("[data-block]");
    await expect(blocks).toHaveCount(4);
    await expect(blocks.nth(0)).toContainText("Morning");
    await expect(blocks.nth(1)).toContainText("Midday");
    await expect(blocks.nth(1)).toContainText("read-only");
    await expect(blocks.nth(2)).toContainText("Afternoon");
    await expect(blocks.nth(3)).toContainText("Next day");
    await expect(page.getByRole("link", { name: /Create the teams/ })).toHaveAttribute("href", "/tickets/teams");
  });

  test("printed, it is one page for the plant contact: its own heading, no buttons, every task, the promises", async ({ page }) => {
    await seeded(page);
    await page.goto("/go-live/timeline");
    await page.emulateMedia({ media: "print" });
    await expect(page.getByRole("heading", { level: 1, name: "Racklore: your first day" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Print or save as PDF" })).toBeHidden();
    await expect(page.locator("[data-block]")).toHaveCount(4);
    await expect(page.getByRole("region", { name: "What the plant can count on" })).toContainText("only reads");
    await expect(page.getByText("Plant contact:")).toBeVisible();
    await page.emulateMedia({ media: "screen" });
    await expect(page.getByRole("button", { name: "Print or save as PDF" })).toBeVisible();
  });
});

test.describe("pilot health", () => {
  test("a pilot that went quiet comes first and is flagged; a simulated plant is labelled, not counted as live", async ({ page }) => {
    await seeded(page);
    await page.goto("/go-live/pilots");
    await expect(page.getByRole("heading", { level: 1, name: "Pilot health" })).toBeVisible();
    const rows = page.locator("[data-pilot]");
    await expect(rows).toHaveCount(3);
    await expect(rows.first()).toHaveAttribute("data-pilot", "Harbor Plant 1");
    await expect(rows.first()).toHaveAttribute("data-quiet", "true");
    await expect(rows.first()).toContainText("Gone quiet");
    await expect(rows.first()).toContainText("No data for 4 days");
    await expect(page.locator('[data-pilot="Rehearsal plant"]')).toContainText("Simulated");
    await expect(page.locator('[data-pilot="Lakeside Bottling"]')).toContainText("4");   // open tickets
    await expect(page.locator('[data-pilot="Lakeside Bottling"]')).toHaveAttribute("data-quiet", "false");
  });
});

test.describe("phone @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  async function noSideways(page: Page) {
    const w = await page.evaluate(() => ({ s: document.documentElement.scrollWidth, c: document.documentElement.clientWidth }));
    expect(w.s).toBeLessThanOrEqual(w.c);
  }

  test("the checklist reads on a phone: no sideways scroll, buttons at least 44px tall", async ({ page }) => {
    await seeded(page);
    await page.goto("/go-live");
    await expect(page.getByText("0 of 10", { exact: true })).toBeVisible();
    await simulate(page, 3);
    await noSideways(page);
    for (const loc of [page.getByRole("button", { name: "Simulate next step" }), item(page, "team_owners").getByRole("link")]) {
      const box = await loc.boundingBox();
      expect(box!.height).toBeGreaterThanOrEqual(43.5);
    }
    await page.getByRole("region", { name: "Rehearsal" }).getByRole("button", { name: "Run the rehearsal (sample)" }).click();
    await expect(page.getByTestId("rehearsal-summary")).toBeVisible();
    await noSideways(page);
  });

  test("the timeline and pilot health also fit", async ({ page }) => {
    await seeded(page);
    await page.goto("/go-live/timeline");
    await expect(page.locator("[data-block]")).toHaveCount(4);
    await noSideways(page);
    await page.goto("/go-live/pilots");
    await expect(page.locator("[data-pilot]")).toHaveCount(3);
    await noSideways(page);
  });
});
