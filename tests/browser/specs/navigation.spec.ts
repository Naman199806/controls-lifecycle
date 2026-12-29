import { expect, test, type Page } from "@playwright/test";
import { openSearch } from "./open-search";

/**
 * Brief 103: navigation and information architecture, on the offline mock build. Section names follow brief 104's
 * strict Plant › Line › Machine hierarchy (the demo user is a line engineer; personas are in personas.spec.ts).
 * Home → Lines → switch line in the context bar → every line section → a machine → every machine section →
 * Ctrl+K to a fault code → back. Checks focus order and that no page shows more than 6 primary tabs.
 * Brief 143: a line has four tabs (Overview · Equipment · Work · Improve), a machine four (Now · Record · Parts and documents
 * · History); every other page is one click away in each one's grouped More menu.
 */

const LINE = { id: "line-a1", name: "Filler line 1" };
const OTHER_LINE = { id: "line-a2", name: "Packaging line 2" };
const MACHINE = { id: "mach-press", name: "Cap press" };

const LINE_SECTIONS = ["Overview", "Equipment", "Work", "Improve", "Handover", "Line main"];
const MACHINE_SECTIONS = ["Now", "Record", "Parts and documents", "History"];
/** Tabs whose pages show as pills under them. */
const WITH_PILLS = new Set(["Work", "Improve", "Parts and documents"]);

async function primaryTabsAtMostSix(page: Page) {
  const tabs = page.locator("[data-primary-tabs]:visible a");
  expect(await tabs.count()).toBeLessThanOrEqual(6);
}

async function visitSections(page: Page, nav: string, labels: string[]) {
  const bar = page.getByRole("navigation", { name: nav });
  // tab names may carry a count badge ("Troubleshoot 2"), so match the label at the start
  const tab = (label: string) => bar.getByRole("link", { name: new RegExp(`^${label}(\\s|\\d|$)`) });
  await expect(bar.getByRole("link")).toHaveText(labels.map((l) => new RegExp(`^${l}(\\s|\\d|$)`)));
  for (const label of labels) {
    await tab(label).click();
    await expect(tab(label)).toHaveAttribute("aria-current", "page");
    await primaryTabsAtMostSix(page);
    if (WITH_PILLS.has(label)) {
      // The section's pages show as pills, the first one active.
      const pills = page.getByRole("navigation", { name: `${label} pages` });
      await expect(pills).toBeVisible();
      await expect(pills.locator('a[aria-current="page"]')).toHaveCount(1);
    }
  }
}

/** The line picker: "All lines" in the context bar's line switcher. */
async function allLines(page: import("@playwright/test").Page) {
  const crumbs = page.getByRole("navigation", { name: "Breadcrumb" });
  await crumbs.getByRole("button", { name: "Switch line" }).click();
  await page.getByRole("menu", { name: "Switch line" }).getByRole("menuitem", { name: "All lines" }).click();
}

test.describe("navigation", () => {
  test("sidebar (briefs 231, 246): pins, then Me, the department's section and Setup; focus order skip link, Go to…, Home, start entries, All pages", async ({ page }) => {
    await page.goto("/");
    const primary = page.getByRole("navigation", { name: "Primary" });
    await expect(primary.locator("[data-nav-ready]")).toHaveAttribute("data-nav-ready", "true");
    await expect(primary.locator("[data-nav-tasks] a").first()).toBeVisible();
    await expect(primary.getByRole("link", { name: "Home" })).toHaveAttribute("aria-current", "page");

    await page.keyboard.press("Tab");
    await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Tab");
    await expect(primary.getByRole("searchbox", { name: "Go to…" })).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(primary.getByRole("link", { name: "Home" })).toBeFocused();
    for (const link of await primary.locator("[data-nav-tasks] a").all()) {
      await page.keyboard.press("Tab");
      await expect(link).toBeFocused();
    }
    await page.keyboard.press("Tab");
    await expect(primary.getByRole("button", { name: /^All pages/ })).toBeFocused();
  });

  test("home → line → switch line → every line section → machine → every machine section → search → back", async ({ page }) => {
    await page.goto("/");
    await page.goto("/lines");
    await expect(page.getByRole("heading", { level: 1, name: "Choose a line" })).toBeVisible();
    await page.getByRole("main").getByRole("link", { name: new RegExp(`^${LINE.name}`) }).click();
    await expect(page).toHaveURL(new RegExp(`/lines/${LINE.id}$`));
    await expect(page.getByRole("heading", { level: 1, name: LINE.name })).toBeVisible();

    // Context bar: Plant › Line › Machines, and the line switcher keeps the section.
    const crumbs = page.getByRole("navigation", { name: "Breadcrumb" });
    await expect(crumbs.getByRole("link", { name: "Akron Assembly" })).toBeVisible();
    await expect(crumbs.getByRole("link", { name: LINE.name })).toBeVisible();
    await page.getByRole("navigation", { name: "Line sections" }).getByRole("link", { name: "Improve" }).click();
    await expect(page).toHaveURL(new RegExp(`/lines/${LINE.id}/kpis$`));
    await crumbs.getByRole("button", { name: "Switch line" }).click();
    await page.getByRole("menu", { name: "Switch line" }).getByRole("menuitem", { name: OTHER_LINE.name }).click();
    await expect(page).toHaveURL(new RegExp(`/lines/${OTHER_LINE.id}/kpis$`));
    await expect(crumbs.getByRole("link", { name: OTHER_LINE.name })).toBeVisible();

    // Line first (brief 104 addendum): "All lines" always opens the line picker.
    await crumbs.getByRole("button", { name: "Switch line" }).click();
    await page.getByRole("menu", { name: "Switch line" }).getByRole("menuitem", { name: LINE.name }).click();
    await expect(page).toHaveURL(new RegExp(`/lines/${LINE.id}/kpis$`));
    await allLines(page);
    await expect(page).toHaveURL(/\/lines$/);
    await page.getByRole("main").locator(`[data-line-choice="${LINE.id}"]`).click();
    await expect(page).toHaveURL(new RegExp(`/lines/${LINE.id}$`));

    await visitSections(page, "Line sections", LINE_SECTIONS);

    // Everything else on the line is in one grouped More menu, one click away.
    await page.getByRole("button", { name: "More", exact: true }).click();
    const lineMore = page.getByRole("menu", { name: "More line sections" });
    await expect(lineMore.getByRole("menuitem")).toHaveCount(24);
    await lineMore.getByRole("menuitem", { name: "Live" }).click();
    await expect(page).toHaveURL(new RegExp(`/lines/${LINE.id}/live`));
    await expect(page.getByRole("button", { name: "More · Live" })).toBeVisible();

    // Into a machine from the context bar.
    await page.getByRole("navigation", { name: "Line sections" }).getByRole("link", { name: "Overview" }).click();
    await crumbs.getByRole("button", { name: "Machines" }).click();
    await page.getByRole("menu", { name: "Choose a machine" }).getByRole("menuitem", { name: MACHINE.name }).click();
    await expect(page.getByRole("heading", { level: 1, name: MACHINE.name })).toBeVisible();
    await expect(page.getByRole("link", { name: "Log a stop" })).toBeVisible();
    await page.getByRole("button", { name: "More actions" }).click();
    await expect(page.getByRole("menu", { name: "More actions" }).getByRole("menuitem")).toHaveText(
      [/Upload PLC project/, "Export report", "HMI view", "Get quotes", "Onboard this line", "Open on the floor", "Labels"]);
    await page.keyboard.press("Escape");
    await expect(page.getByRole("button", { name: "More actions" })).toBeFocused();

    await visitSections(page, "Machine sections", MACHINE_SECTIONS);

    // Search everywhere: Ctrl+K to the fault code, then back.
    const before = page.url();
    const box = await openSearch(page);
    await box.fill("E-415");
    const option = page.getByRole("listbox", { name: "Search results" }).getByRole("option").filter({ hasText: MACHINE.name }).filter({ hasText: "E-415" }).first();
    await expect(option).toBeVisible();
    await option.click();
    await expect(page).toHaveURL(new RegExp(`/machines/${MACHINE.id}/troubleshoot`));
    await expect(page.getByRole("button", { name: "More · Ask / fault code" })).toBeVisible();
    await page.goBack();
    await expect(page).toHaveURL(before);
  });

  test("search is keyboard only: arrows, Enter, Escape returns focus", async ({ page }) => {
    await page.goto(`/lines/${LINE.id}`);
    const trigger = page.getByRole("button", { name: /^Search/ });
    await trigger.click();
    const box = page.getByRole("combobox", { name: /Search machines/ });
    const options = page.getByRole("listbox", { name: "Search results" }).getByRole("option");
    await box.fill("line");
    await expect(options.nth(1)).toBeVisible();
    await expect(box).toHaveAttribute("aria-activedescendant", /opt-0$/);
    await page.keyboard.press("ArrowDown");
    await expect(box).toHaveAttribute("aria-activedescendant", /opt-1$/);
    await expect(options.nth(1)).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("ArrowUp");
    await expect(box).toHaveAttribute("aria-activedescendant", /opt-0$/);
    await box.fill("shift report");
    await expect(options.first()).toContainText("Shift report");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`/lines/${LINE.id}/shift$`));

    await page.keyboard.press("Control+k");
    await expect(box).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(box).toBeHidden();
    await expect(page.getByRole("button", { name: /^Search/ })).toBeVisible();
  });

  test("Connect data links to every way data gets in, with Uploads as its tab", async ({ page }) => {
    // Brief 246: Connect data is controls' page (none elsewhere), so this runs as Controls.
    await page.addInitScript(() => window.localStorage.setItem("cl.persona.v1", JSON.stringify({ persona: "controls", home_line_id: "line-a1" })));
    await page.goto("/add-data");
    await expect(page.getByRole("heading", { level: 1, name: "Connect data" })).toBeVisible();
    for (const title of ["Upload files", "Import assets", "Import work orders", "MES and downtime", "Process data", "HMI alarms", "Capture nameplate", "Walkdown", "Integrations"]) {
      await expect(page.getByRole("main").getByRole("link", { name: new RegExp(`^${title}`) })).toBeVisible();
    }
    await page.goto("/import/assets");
    await expect(page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Connect data" })).toHaveAttribute("aria-current", "page");
    await page.goto("/upload");
    const tabs = page.getByRole("navigation", { name: "Connect data tabs" });
    await expect(tabs.getByRole("link", { name: "Uploads" })).toHaveAttribute("aria-current", "page");
    await tabs.getByRole("link", { name: "Connect data" }).click();
    await expect(page).toHaveURL(/\/add-data$/);
  });

  test("phone: bottom bar, More opens the menu, capture button on every page, voice inside it", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`/lines/${LINE.id}`);
    const bar = page.getByRole("navigation", { name: "Phone" });
    await expect(bar.getByRole("link")).toHaveText(["Home", "Lines", "Incidents"]);
    await expect(bar.getByRole("button")).toHaveText(["", "Search", "More"]);   // the unnamed one is the round capture button
    await page.getByRole("button", { name: "Capture", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "Capture" }).getByRole("link", { name: "Voice mode" })).toHaveAttribute("href", `/voice/${LINE.id}`);
    await page.keyboard.press("Escape");
    await bar.getByRole("button", { name: "More" }).click();
    const drawer = page.getByRole("dialog", { name: "Navigation" });
    // the same sections; one shuts and opens again on a tap
    await expect(drawer.getByRole("link", { name: "Tickets" })).toBeVisible();
    await drawer.getByRole("button", { name: /^All pages/ }).click();
    await drawer.getByRole("button", { name: "Setup" }).click();
    await expect(drawer.getByRole("link", { name: "Settings", exact: true })).toBeHidden();
    await drawer.getByRole("button", { name: "Setup" }).click();
    await expect(drawer.getByRole("link", { name: "Settings", exact: true })).toBeVisible();
    await page.keyboard.press("Escape");
    await bar.getByRole("button", { name: "Search" }).click();
    await expect(page.getByRole("combobox", { name: /Search machines/ })).toBeFocused();
  });
});
