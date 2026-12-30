import { expect, test, type Page } from "@playwright/test";
import { paint } from "./settle";

/**
 * Brief 104: role workspaces on the offline mock build. Signs in "as" each persona (the mock keeps the demo user's
 * own choice in localStorage, exactly where the Workspace menu writes it) and checks the landing page, the sidebar,
 * and that manager pages show no catalog numbers or controller terms. Plus the Workspace switch itself, the context
 * bar switchers (hotfix #117 fixed-position menus) and the machine-scoped pages that moved under the machine.
 *
 * SCREENSHOTS=1 also writes docs/screenshots/104/<persona>-<width>.png.
 */

const KEY = "cl.persona.v1";
const LINE = { id: "line-a1", name: "Filler line 1" };
const SHOTS = process.env.SCREENSHOTS === "1";
const shotsDir = "../../docs/screenshots/104";

// Catalog numbers (1756-L83E, 22F-D013N104, 2080-LC50...) and controller words never belong on manager pages.
const CATALOG = /\b\d{2,4}[A-Z]?-[A-Z]{1,3}\d/;
const PLC_TERMS = /\b(PLC|L5X|ladder|rung|firmware|controller tag|I\/O module)\b/i;

// `auto`: the persona is the starting one, not picked by the person, so Home keeps its per-persona landing (brief 183:
// a persona the person picked opens the role's Home instead; that is covered by home-by-role and role-nav).
async function as(page: Page, profile: { persona: string; home_line_id?: string | null }) {
  // Seed once per tab, like a real login: later navigations keep what the user changed (My lines, Workspace).
  await page.addInitScript(([k, v]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(k, v);
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [KEY, JSON.stringify({ ...profile, auto: true })] as const);
}

/** The department's pages are under All pages, whose links are only there once it is open. */
async function area(page: Page) {
  const primary = page.getByRole("navigation", { name: "Primary" });
  const all = primary.getByRole("button", { name: /^All pages/ });
  if ((await all.getAttribute("aria-expanded")) === "false") await all.click();
  return primary.locator('[data-nav-section="area"] a');
}

async function sidebar(page: Page) {
  const primary = page.getByRole("navigation", { name: "Primary" });
  await expect(primary.locator("[data-nav-persona]")).not.toHaveAttribute("data-nav-persona", "loading");
  return primary.getByRole("link");
}

/** Briefs 221, 231: the persona's pins (its department's defaults). Returns the pinned links. */
async function pins(page: Page) {
  await sidebar(page);
  const primary = page.getByRole("navigation", { name: "Primary" });
  await expect(primary.locator("[data-nav-ready]")).toHaveAttribute("data-nav-ready", "true");
  return primary.locator("[data-nav-pins] a");
}

async function noDeviceDetail(page: Page) {
  const text = await page.getByRole("main").innerText();
  expect(text).not.toMatch(CATALOG);
  expect(text).not.toMatch(PLC_TERMS);
}

async function shoot(page: Page, name: string) {
  if (!SHOTS) return;
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    await paint(page);
    await page.screenshot({ path: `${shotsDir}/${name}-${width}.png`, fullPage: true });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}

test.describe("personas", () => {
  test("engineer: lands on their line, the line owner's sidebar", async ({ page }) => {
    await as(page, { persona: "engineer", home_line_id: LINE.id });
    await page.goto("/");
    await expect(page).toHaveURL(/\/$/);                                                       // Home stays Home
    await expect(page.getByRole("heading", { level: 1, name: `Home · ${LINE.name}` })).toBeVisible();
    await page.getByRole("main").getByRole("link", { name: "Open the line" }).click();
    await expect(page).toHaveURL(new RegExp(`/lines/${LINE.id}$`));
    await expect(page.getByRole("heading", { level: 1, name: LINE.name })).toBeVisible();
    await expect(await pins(page)).toHaveText(["Home"]);                          // brief 246: the department's pages are the sidebar section
    await expect((await area(page)).first()).toHaveText("My lines");
    await expect(page.getByRole("combobox", { name: "Role" })).toHaveValue("engineer");
    await expect(page.getByRole("navigation", { name: "Line sections" }).getByRole("link"))
      .toHaveText(["Overview", "Equipment", "Work", "Improve", "Handover", "Line main"]);   // briefs 143, 178
    await shoot(page, "engineer");
  });

  test("manager: plant scorecard with the abnormal-downtime banner, line story, no device detail", async ({ page }) => {
    await as(page, { persona: "manager" });
    await page.goto("/");
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole("heading", { level: 1, name: "Plant scorecard" })).toBeVisible();
    await expect(await pins(page)).toHaveText(["Home"]);
    await expect((await area(page)).first()).toHaveText("Plant");
    const banner = page.getByRole("alert").filter({ hasText: "Abnormal downtime today" });
    await expect(banner).toContainText("Packaging line 2");
    await expect(banner).toContainText("more than 2× the line's median day over the previous 30 days");
    const cards = page.locator("[data-line-card]");
    await expect(cards).toHaveCount(4);
    await expect(cards.first()).toHaveAttribute("data-line-card", LINE.id);        // most expensive downtime first
    await noDeviceDetail(page);
    await shoot(page, "manager");

    await cards.first().click();
    await expect(page).toHaveURL(new RegExp(`/lines/${LINE.id}/story$`));
    await expect(page.getByRole("heading", { level: 1, name: /line story/ })).toBeVisible();
    for (const part of ["What happened", "Why", "What we are doing"]) {
      await expect(page.getByRole("region", { name: part }).getByRole("listitem").first()).toBeVisible();
    }
    await expect(page.getByText("Top improvement")).toBeVisible();
    await expect(page.getByText("Roadmap risk")).toBeVisible();
    await noDeviceDetail(page);
    await shoot(page, "manager-line-story");

    await page.goto("/reports");
    await expect(page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Reports" })).toHaveAttribute("aria-current", "page");
    await noDeviceDetail(page);
  });

  test("maintenance: lands on My work with big tools, short sidebar, no KPI charts", async ({ page }) => {
    await as(page, { persona: "maintenance", home_line_id: LINE.id });
    await page.goto("/");
    await expect(page).toHaveURL(/\/my-work$/);
    await expect(page.getByRole("heading", { level: 1, name: "My work" })).toBeVisible();
    await expect(await pins(page)).toHaveText(["Home"]);
    await expect(await area(page)).toHaveText(["My machines", "Work orders", "PM", "Spares", "Fault history", "Machines", "Floor view", "Incidents"]);
    const main = page.getByRole("main");
    for (const tool of ["Fault code", "Scan or type a machine", "Find a part in stock"]) await expect(main.getByText(tool, { exact: true })).toBeVisible();
    await expect(main.getByRole("link", { name: "Voice mode" })).toBeVisible();
    await expect(main.getByText("PMs due today or overdue")).toBeVisible();
    await expect(main.getByRole("img", { name: /OEE/ })).toHaveCount(0);
    await expect(main.getByText(/roadmap/i)).toHaveCount(0);

    // Type a machine name: opens the machine.
    await main.getByLabel("Scan or type a machine").fill("cap press");
    await main.getByRole("button", { name: "Open" }).click();
    await expect(page).toHaveURL(/\/machines\/mach-press$/);
    await page.goBack();
    await shoot(page, "maintenance");

    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.getByRole("navigation", { name: "Phone" }).getByRole("link")).toHaveText(["My work", "Incidents", "Spares"]);
  });

  test("switching role in the sidebar opens that role's Home; any page is still reachable", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("combobox", { name: "Role" })).toHaveValue("engineer");
    await page.getByRole("combobox", { name: "Role" }).selectOption("manager");
    await expect(page.getByRole("heading", { level: 1, name: "Home · Plant manager" })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("heading", { level: 1, name: "Home · Plant manager" })).toBeVisible();
    // A manager can still open any machine page (search, links): roles shape, never block.
    await page.goto("/machines/mach-press/troubleshoot");
    await expect(page.getByRole("button", { name: "More · Ask / fault code" })).toBeVisible();             // brief 143: under More
    await page.getByRole("combobox", { name: "Role" }).selectOption("maintenance");
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole("heading", { level: 1, name: "Home · Maintenance" })).toBeVisible();
  });

  test("context bar: each switcher opens and picks a sibling, keeping the section", async ({ page }) => {
    await page.goto("/machines/mach-press/pm");
    const crumbs = page.getByRole("navigation", { name: "Breadcrumb" });
    await expect(page.getByRole("heading", { level: 1, name: "PM plan" })).toBeVisible();
    await crumbs.getByRole("button", { name: "Switch machine" }).click();
    await page.getByRole("menu", { name: "Switch machine" }).getByRole("menuitem", { name: "Filler PLC cell" }).click();
    await expect(page).toHaveURL(/\/machines\/mach-filler\/pm$/);
    await expect(page.getByRole("button", { name: "More · PM plan" })).toBeVisible();                       // brief 143: under More

    await crumbs.getByRole("button", { name: "Switch line" }).click();
    await expect(page.getByRole("menu", { name: "Switch line" }).getByRole("menuitem", { name: "Packaging line 2" })).toBeVisible();
    await page.keyboard.press("Escape");
    await crumbs.getByRole("button", { name: "Switch plant" }).click();
    await expect(page.getByRole("menu", { name: "Switch plant" }).getByRole("menuitem").first()).toBeVisible();
    await page.keyboard.press("Escape");
  });

  test("strict hierarchy: machine tools live on the machine, old line links redirect", async ({ page }) => {
    await page.goto("/machines/mach-filler/performance");
    await expect(page.getByRole("heading", { level: 1, name: "OEE & downtime" })).toBeVisible();
    await expect(page.getByText("Downtime by reason")).toBeVisible();
    await page.goto("/machines/mach-filler/history");
    await expect(page.getByRole("heading", { level: 1, name: "What has happened to this machine?" })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Machine sections" }).getByRole("link", { name: "History" })).toHaveAttribute("aria-current", "page");
    // Brief 143: the other maintenance pages moved under the machine's More menu; their URLs did not change.
    for (const [path, title, item] of [["downtime", "Downtime log", "Downtime log"], ["loto", "LOTO", "Lockout (LOTO)"], ["work-orders", "Work orders", "Work orders"],
      ["incidents", "Incidents", "Stops"], ["changes", /PLC changes|Program changes/, "PLC changes"]] as const) {
      await page.goto(`/machines/mach-filler/${path}`);
      await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
      await expect(page.getByRole("button", { name: `More · ${item}` })).toBeVisible();
    }
    await page.goto(`/lines/${LINE.id}/pm`);
    await expect(page.getByRole("heading", { level: 1, name: "PMs due" })).toBeVisible();
    await expect(page.getByRole("main").getByRole("link", { name: "Cap press" }).first()).toHaveAttribute("href", "/machines/mach-press/pm");
    await page.goto(`/lines/${LINE.id}/pm?machine=mach-press`);
    await expect(page).toHaveURL(/\/machines\/mach-press\/pm$/);
    await page.goto(`/lines/${LINE.id}/kpis?machine=mach-press`);
    await expect(page).toHaveURL(/\/machines\/mach-press\/performance$/);
  });

  test("line first: picker lists My lines then All lines; picking my lines in Settings; one line skips the picker", async ({ page }) => {
    await as(page, { persona: "engineer" });
    await page.goto("/");
    await expect(page.getByText("Start with your lines.")).toBeVisible();
    await page.goto("/lines");
    await expect(page.getByRole("heading", { level: 1, name: "Choose a line" })).toBeVisible();
    await expect(page.getByText("Which lines are yours?")).toBeVisible();
    const card = page.locator(`[data-line-choice="${LINE.id}"]`);
    for (const label of ["Owner", "OEE today", "Open incidents"]) await expect(card).toContainText(label);
    await shoot(page, "line-picker");

    await page.goto("/settings/lines");
    await page.getByRole("checkbox", { name: LINE.name }).check();
    await page.getByRole("checkbox", { name: "Packaging line 2" }).check();
    await page.getByRole("button", { name: "Save my lines" }).click();
    await expect(page.getByRole("status")).toHaveText("Saved: 2 lines.");
    await expect(page.getByText("Unconfirmed")).toHaveCount(2);

    await page.goto("/lines");
    await expect(page.getByRole("heading", { level: 2 }).first()).toHaveText("My lines");
    await expect(page.getByRole("heading", { level: 2, name: /^All lines in / }).first()).toBeVisible();
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1, name: `Home · ${LINE.name}` })).toBeVisible();   // the first line I own is home

    await page.goto("/settings/lines");
    await page.getByRole("checkbox", { name: "Packaging line 2" }).uncheck();
    await page.getByRole("button", { name: "Save my lines" }).click();
    await expect(page.getByRole("status")).toHaveText("Saved: 1 line.");
    await page.goto("/lines");
    await expect(page).toHaveURL(new RegExp(`/lines/${LINE.id}$`));     // one line: the picker skips itself
    await page.goto("/lines?all=1");
    await expect(page.getByRole("heading", { level: 1, name: "Choose a line" })).toBeVisible();
  });

  test("manager line filter is remembered; Notes and Line main open from the More menus", async ({ page }) => {
    await as(page, { persona: "manager" });
    await page.goto("/");
    const cards = page.locator("[data-line-card]");
    await expect(cards).toHaveCount(4);
    await page.getByText("Lines:").click();
    await page.getByRole("group", { name: "Choose lines" }).getByRole("checkbox", { name: "Packaging line 2" }).check();
    await expect(cards).toHaveCount(1);
    await page.reload();
    await expect(cards).toHaveCount(1);
    await expect(cards.first()).toHaveAttribute("data-line-card", "line-a2");
    await page.getByText("Lines:").click();
    await page.getByRole("group", { name: "Choose lines" }).getByRole("radio", { name: "All lines" }).check();
    await expect(cards).toHaveCount(4);

    await page.goto("/machines/mach-press");
    await page.getByRole("button", { name: "More", exact: true }).click();
    await page.getByRole("menu", { name: "More machine sections" }).getByRole("menuitem", { name: "Notes" }).click();
    await expect(page).toHaveURL(/\/machines\/mach-press\/knowledge$/);
    await expect(page.getByRole("heading", { level: 1, name: "Knowledge" })).toBeVisible();
    await page.goto(`/lines/${LINE.id}`);
    await page.getByRole("navigation", { name: "Line sections" }).getByRole("link", { name: "Line main" }).click();
    await expect(page).toHaveURL(new RegExp(`/lines/${LINE.id}/hub$`));
    await expect(page.getByRole("heading", { level: 1, name: "Line main" })).toBeVisible();
  });
});
