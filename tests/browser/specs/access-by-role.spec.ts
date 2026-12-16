import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readdirSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { accessForPath, pageForPath, viewerFor, viewOf } from "../../../apps/web/features/access/logic";

/**
 * Brief 230: access by role. Mock project (offline web build). The audit visits every web route as each of the eight
 * departments and as an admin, and checks the page is open, read-only or blocked as the matrix says. Each persona
 * writes a table to tests/browser/access-report/ (a CI artifact).
 */
const TENANT = ["cl.active-tenant.v1", "0193a000-0000-7000-8000-00000000acme"] as const;
const VIEWER_KEY = "rl.access.viewer";
const PERSONA_KEY = "cl.persona.v1";
const ME = "00000000-0000-7000-8000-00000000me01";
const APP = join(__dirname, "../../../apps/web/app");
const REPORT = join(__dirname, "../access-report");

type Persona = { name: string; department: string; level: string; admin?: boolean };
const PERSONAS: Persona[] = [
  { name: "plant-leadership", department: "plant_leadership", level: "manager" },
  { name: "production", department: "production", level: "lead" },
  { name: "maintenance", department: "maintenance", level: "individual" },
  { name: "quality", department: "quality", level: "individual" },
  { name: "controls", department: "controls", level: "individual" },
  { name: "process-engineering", department: "process_engineering", level: "lead" },
  { name: "continuous-improvement", department: "continuous_improvement", level: "lead" },
  { name: "npi", department: "npi", level: "individual" },
  { name: "admin", department: "maintenance", level: "individual", admin: true },
];

/** A real sample id for each [param], so pages render something. */
const SAMPLES: [RegExp, string][] = [
  [/^\/lines\/\[id\]/, "line-a1"], [/^\/machines\/\[id\]/, "mach-press"], [/^\/plants\/\[id\]/, "plant-a"],
  [/^\/departments\/\[id\]/, "quality"],
];

function routes(dir = APP, prefix = ""): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) return name.startsWith("_") || name.startsWith("(") ? [] : routes(full, `${prefix}/${name}`);
    return name === "page.tsx" ? [prefix || "/"] : [];
  }).sort();
}

const concrete = (route: string) => {
  const sample = SAMPLES.find(([rx]) => rx.test(route))?.[1] ?? "x1";
  return route.replace("[id]", sample).replace(/\[[^\]]+\]/g, "x1");
};

async function as(page: Page, who: Persona) {
  await page.addInitScript(([key, value, tenantKey, tenant]) => {
    window.localStorage.setItem(key, value);
    window.localStorage.setItem(tenantKey, tenant);
  }, [VIEWER_KEY, JSON.stringify(who), ...TENANT] as const);
}

const viewFor = (who: Persona) => viewOf(viewerFor(who), {
  userId: ME, adminName: "Dana Ortiz (sample)", visiblePeople: who.admin || who.level !== "individual" ? null : [ME],
});

test.describe("access audit: every route, nine personas", () => {
  for (const who of PERSONAS) {
    test(`${who.name} gets exactly what the matrix says`, async ({ page }) => {
      test.setTimeout(600_000);
      await as(page, who);
      const view = viewFor(who);
      const table = ["| Route | Page | Expected | Got |", "|---|---|---|---|"];
      const wrong: string[] = [];
      for (const route of routes()) {
        const path = concrete(route);
        if (!pageForPath(path)) continue;                       // sign-in and tokened pages have no role
        await page.goto(path, { waitUntil: "domcontentloaded" });
        const marker = page.locator("[data-no-access], [data-access]").first();
        await marker.waitFor({ state: "attached", timeout: 15_000 }).catch(() => {});
        // A page that redirects is judged where it lands.
        const found = accessForPath(new URL(page.url()).pathname, view);
        if (!found) continue;
        const got = await marker.evaluate((el) => (el.hasAttribute("data-no-access") ? "none" : el.getAttribute("data-access") ?? "?"), undefined, { timeout: 2_000 }).catch(() => "nothing");
        table.push(`| ${route} | ${found.key} | ${found.access} | ${got}${got === found.access ? "" : " ✗"} |`);
        if (got !== found.access) wrong.push(`${route}: expected ${found.access}, got ${got}`);
      }
      mkdirSync(REPORT, { recursive: true });
      writeFileSync(join(REPORT, `${who.name}.md`), `# ${who.name}\n\n${table.join("\n")}\n`);
      expect(wrong).toEqual([]);
    });
  }
});

test.describe("blocked, read-only and widened @ 1440", () => {
  const tech = PERSONAS.find((p) => p.name === "maintenance")!;

  test("a blocked page says who to ask and takes a request; it is never blank", async ({ page }) => {
    await as(page, tech);
    await page.goto("/settings/team");
    await expect(page.getByRole("heading", { name: "You don’t have access to Settings" })).toBeVisible();
    await expect(page.getByText("Ask Dana Ortiz (sample).")).toBeVisible();
    await page.getByRole("button", { name: "Request access" }).click();
    await expect(page.getByRole("status").filter({ hasText: "makes a ticket for Dana Ortiz" })).toBeVisible();
  });

  test("a read-only page says so and hides the controls that change it", async ({ page }) => {
    await as(page, tech);
    await page.goto("/settings/kpis");
    await expect(page.locator("[data-read-only-note]")).toBeVisible();
    await expect(page.locator('[data-access="read-only"]').getByRole("button", { name: /^(\+ )?(New|Add|Create|Save)/ })).toHaveCount(0);
  });

  test("the role switcher applies the same matrix", async ({ page }) => {
    await page.addInitScript(([pk, tk, tenant]) => {
      if (window.sessionStorage.getItem("cl.test.seeded")) return;   // or each visit would undo the switch
      window.localStorage.setItem(pk, JSON.stringify({ persona: "maintenance" }));
      window.localStorage.setItem(tk, tenant);
      window.sessionStorage.setItem("cl.test.seeded", "1");
    }, [PERSONA_KEY, ...TENANT] as const);
    await page.goto("/admin/pilots");
    await expect(page.getByRole("heading", { name: "You don’t have access to Admin" })).toBeVisible();
    await page.getByRole("combobox", { name: "Role" }).selectOption("manager");
    await expect(page).toHaveURL(/\/$/);
    await page.goto("/admin/pilots");
    await expect(page.locator('[data-access="open"]')).toBeAttached();
  });

  test("an admin widens a page and can take the widening back", async ({ page }) => {
    await as(page, PERSONAS.find((p) => p.admin)!);
    await page.goto("/settings/access");
    await page.getByLabel("Page", { exact: true }).selectOption("settings");
    await page.getByLabel("Department", { exact: true }).selectOption("quality");
    await page.getByRole("button", { name: "Widen" }).click();
    await expect(page.getByText("Settings: Quality, all levels · Read only")).toBeVisible();
    await page.getByRole("button", { name: "Remove widening of Settings for Quality" }).click();
    await expect(page.getByText("Nothing: every role has the fixed access.")).toBeVisible();
  });
});
