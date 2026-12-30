import { expect, test, type Page } from "@playwright/test";
import { openSearch } from "./open-search";

/**
 * Brief 183: one role control, and each role sees only what it needs. Mock project (offline web build).
 * The demo user is an owner of Acme Plastics (admin scope) and a plain member of Lakeside Bottling (no admin scope).
 */

const PERSONA_KEY = "cl.persona.v1";
const TENANT_KEY = "cl.active-tenant.v1";
const ACME = "0193a000-0000-7000-8000-00000000acme";
const LAKESIDE = "0193a000-0000-7000-8000-0000lakeside";
const PERSONA_OF: Record<string, string> = { manager: "manager", maintenance: "maintenance", "line-owner": "engineer" };

async function as(page: Page, role: keyof typeof PERSONA_OF, tenant = ACME) {
  await page.addInitScript(([pk, persona, tk, tenant]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona, home_line_id: "line-a1" }));
    window.localStorage.setItem(tk, tenant);
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [PERSONA_KEY, PERSONA_OF[role], TENANT_KEY, tenant] as const);
}

const primary = (page: Page) => page.getByRole("navigation", { name: "Primary" });
const pins = (page: Page) => primary(page).locator("[data-nav-pins] a");
const area = (page: Page) => primary(page).locator('[data-nav-section="area"] a');
const roleControl = (page: Page) => page.getByRole("combobox", { name: "Role" });

async function ready(page: Page) {
  await expect(primary(page).locator("[data-nav-persona]")).not.toHaveAttribute("data-nav-persona", "loading");
  await expect(roleControl(page)).toBeVisible();
}

test.describe("one role, and role navigation @ 1440", () => {
  test("one control: the sidebar's Role; Home has no switch, only a Change role link that focuses it", async ({ page }) => {
    await as(page, "manager");
    await page.goto("/");
    await ready(page);
    await expect(page.getByRole("combobox", { name: /workspace|role/i })).toHaveCount(1);
    await expect(page.getByRole("radiogroup")).toHaveCount(0);
    await expect(roleControl(page).locator("option")).toHaveText(["Line owner", "Plant manager", "Maintenance", "Quality", "Controls"]);
    await expect(page.getByRole("heading", { level: 1, name: "Home · Plant manager" })).toBeVisible();
    await page.getByRole("button", { name: "Change role" }).click();
    await expect(roleControl(page)).toBeFocused();
  });

  test("switching role changes Home and the sidebar without a reload", async ({ page }) => {
    await as(page, "manager");
    await page.goto("/");
    await ready(page);
    await page.evaluate(() => { (window as unknown as { __same?: boolean }).__same = true; });
    await primary(page).getByRole("button", { name: /^All pages/ }).click();      // its links are only there once it is open
    await expect(area(page).first()).toHaveText("Plant");
    await roleControl(page).selectOption("maintenance");
    await expect(page.getByRole("heading", { level: 1, name: "Home · Maintenance" })).toBeVisible();
    await expect(area(page).first()).toHaveText("My machines");
    expect(await page.evaluate(() => (window as unknown as { __same?: boolean }).__same)).toBe(true);
  });

  test("a plant manager without admin scope has no Settings or Admin and no Setup section", async ({ page }) => {
    await as(page, "manager", LAKESIDE);
    await page.goto("/");
    await ready(page);
    await expect(pins(page)).toHaveText(["Home"]);
    await primary(page).getByRole("button", { name: /^All pages/ }).click();
    await expect(primary(page).getByRole("button", { name: "Setup" })).toHaveCount(0);
    await expect(primary(page).locator("[data-nav-tasks]").getByRole("link", { name: "Reports" })).toBeVisible();
    for (const name of ["Settings", "Admin"]) await expect(primary(page).getByRole("link", { name, exact: true })).toHaveCount(0);
  });

  test("an admin has Settings under Setup whatever the role", async ({ page }) => {
    for (const role of ["manager", "maintenance", "line-owner"] as const) {
      await page.context().clearCookies();
      await as(page, role);
      await page.goto("/");
      await ready(page);
      const all = primary(page).getByRole("button", { name: /^All pages/ });
      if ((await all.getAttribute("aria-expanded")) === "false") await all.click();
      await expect(primary(page).getByRole("link", { name: "Settings", exact: true }), role).toBeVisible();
      await page.evaluate(() => window.sessionStorage.clear());
    }
  });

  test("a page outside the role still opens by its address, with a thin banner and no 404", async ({ page }) => {
    await as(page, "manager", LAKESIDE);
    await page.goto("/spares");
    await ready(page);
    const banner = page.locator("[data-role-banner]");
    await expect(banner).toContainText("This page is usually used by");
    await expect(banner).toContainText("Maintenance");
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
    await expect(page.getByText("This page could not be found")).toHaveCount(0);
    await banner.getByRole("button", { name: "Switch to Maintenance" }).click();   // the first role that uses the page
    await expect(page.locator("[data-role-banner]")).toHaveCount(0);
    await expect(roleControl(page)).toHaveValue("maintenance");
    await page.goto("/reports");
    await expect(page.locator("[data-role-banner]")).toHaveCount(0);
  });

  test("search finds any page the person can open, and no admin page they can't", async ({ page }) => {
    await as(page, "manager", LAKESIDE);
    await page.goto("/");
    await ready(page);
    const box = await openSearch(page);
    await box.fill("spares");
    await expect(page.getByRole("dialog").getByRole("option").filter({ hasText: "Parts" }).first()).toBeVisible();   // brief 231
    await box.fill("settings");
    await expect(page.getByRole("dialog").getByRole("option").filter({ hasText: /^Settings/ })).toHaveCount(0);
    await box.fill("press");
    await expect(page.getByRole("dialog")).toContainText(/press/i);     // machines are records and still found
  });

  test("line tabs follow the role: no Work tab for a manager, no Improve tab for maintenance", async ({ page }) => {
    const tabs = (p: Page) => p.getByRole("navigation", { name: "Line sections" });
    await as(page, "manager", LAKESIDE);
    await page.goto("/lines/line-a1");
    await ready(page);
    await expect(tabs(page).getByRole("link", { name: "Improve" })).toBeVisible();
    await expect(tabs(page).getByRole("link", { name: "Work" })).toHaveCount(0);
    await page.goto("/lines/line-a1/work");            // brief 230: the tab is hidden, the page still opens for a manager (its matrix says open)
    await expect(page.getByRole("main")).toBeVisible();
    await roleControl(page).selectOption("maintenance");
    await expect(tabs(page).getByRole("link", { name: "Work" })).toBeVisible();
    await expect(tabs(page).getByRole("link", { name: "Improve" })).toHaveCount(0);
  });
});
