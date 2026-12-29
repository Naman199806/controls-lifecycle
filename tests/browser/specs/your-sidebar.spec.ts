import { expect, test, type Locator, type Page } from "@playwright/test";

/**
 * Briefs 221, 231 and 246: your sidebar. Mock project (offline web build: preferences live in this browser, labelled sample).
 * Department defaults, pin / unpin (8 at most), reorder by drag and by buttons, rename, headings, reset, a plant admin's lock, a role
 * change hiding a pin, the phone, the keyboard, and New ticket.
 * The demo user is an owner of Acme Plastics and a plain member of Lakeside Bottling (no admin pages there).
 */

const PERSONA_KEY = "cl.persona.v1";
const TENANT_KEY = "cl.active-tenant.v1";
const ACME = "0193a000-0000-7000-8000-00000000acme";
const LAKESIDE = "0193a000-0000-7000-8000-0000lakeside";
const ME = "00000000-0000-7000-8000-00000000me01";

interface Seed { persona?: string; tenant?: string; pins?: { key: string; label?: string }[] | null }

// Brief 246: a person starts with Home only (their department's pages are the sidebar section). Most tests here are about
// pinning, so they start from the five pages a maintenance technician pinned.
const MAINTENANCE_PINS = ["home", "incidents", "floor", "capture", "select"].map((key) => ({ key }));

async function as(page: Page, { persona = "maintenance", tenant = ACME, pins = persona === "maintenance" ? MAINTENANCE_PINS : null }: Seed = {}) {
  await page.addInitScript(([pk, p, tk, t, sk, sv]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, p);
    window.localStorage.setItem(tk, t);
    if (sv) window.localStorage.setItem(sk, sv);
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [PERSONA_KEY, JSON.stringify({ persona, home_line_id: "line-a1" }), TENANT_KEY, tenant,
    `rl.sidebar.v1:${tenant}:${ME}`, pins ? JSON.stringify({ pins, groups: [] }) : ""] as const);
}

const primary = (page: Page) => page.getByRole("navigation", { name: "Primary" });
const pinned = (page: Page) => primary(page).locator("[data-nav-pins] a, [data-nav-group] a");
const panel = (page: Page) => page.getByRole("dialog", { name: "Customize sidebar" });
/** Brief 375: the sections sit under All pages. */
async function openAll(page: Page, within: Locator = primary(page)) {
  const all = within.getByRole("button", { name: /^All pages/ });
  if ((await all.getAttribute("aria-expanded")) === "false") await all.click();
}
const header = (page: Page, name: string) => primary(page).getByRole("button", { name: new RegExp(`^${name}(\\s*\\d+.*)?$`) });

async function ready(page: Page) {
  await expect(primary(page).locator("[data-nav-ready]")).toHaveAttribute("data-nav-ready", "true");
}

async function open(page: Page) {
  await page.getByRole("button", { name: "Customize sidebar" }).click();
  await expect(panel(page)).toBeVisible();
}

const done = (page: Page) => panel(page).getByRole("button", { name: "Done" }).click();
const MAINTENANCE = ["Home", "Incidents", "Floor view", "Capture a fix", "Find a part"];

test.describe("your sidebar @ 1440", () => {
  // Brief 246: each department's section is its row in docs/departments.md; Me and Setup come with it.
  const WEEKLY = /^Weekly review/;
  const DEFAULTS: [string, string, (string | RegExp)[]][] = [
    ["engineer", "Production", ["My lines", "Tickets", "Floor view", "Operator rounds", "Changeovers", WEEKLY, "Line book", "Projects"]],
    ["maintenance", "Maintenance", ["My machines", "Work orders", "PM", "Spares", "Fault history", "Machines", "Floor view", "Incidents"]],
    ["quality", "Quality", ["My lines", "Tickets", "Incidents", "Operator rounds", "Line book", WEEKLY, "Reports"]],
    ["controls", "Controls", ["Machines", "What changed", "HMI screens", "Connect data", "Data health", "Tickets", "Line book"]],
    ["manager", "Plant leadership", ["Plant", "Departments", "Goals", WEEKLY, "Projects", "Tickets", "Reports", "People", "My team", "My department"]],
  ];
  for (const [persona, dept, labels] of DEFAULTS) {
    test(`${persona}: starts with Home pinned over its department's section`, async ({ page }) => {
      await as(page, { persona, pins: null });
      await page.goto("/reports");
      await ready(page);
      await expect(pinned(page)).toHaveText(["Home"]);
      await openAll(page);
      for (const name of ["Me", dept]) await expect(header(page, name)).toBeVisible();   // Setup is for admins only
      await expect(primary(page).locator('[data-nav-section="area"] a')).toHaveText(labels);
    });
  }

  test("Quality does not see HMI screens, PLC changes or Spares; opening them by address asks for access", async ({ page }) => {
    await as(page, { persona: "quality", pins: null });
    await page.goto("/");
    await ready(page);
    for (const name of ["HMI screens", "What changed", "Spares"]) await expect(primary(page).getByRole("link", { name })).toHaveCount(0);
    await page.goto("/spares");
    await expect(page.getByRole("button", { name: "Request access" })).toBeVisible();
  });

  test("Tickets and Projects are one click; /work-orders is the Work orders page", async ({ page }) => {
    await as(page, { persona: "engineer" });
    await page.goto("/");
    await ready(page);
    await primary(page).locator("[data-nav-tasks]").getByRole("link", { name: "Tickets" }).click();
    await expect(page).toHaveURL(/\/tickets$/);
    await openAll(page);
    await primary(page).getByRole("link", { name: "Projects" }).click();
    await expect(page).toHaveURL(/\/projects$/);
    await page.goto("/work-orders");
    await ready(page);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Work orders");
  });

  test("pin and unpin, kept after a reload, labelled sample", async ({ page }) => {
    await as(page);
    await page.goto("/");
    await ready(page);
    await open(page);
    await expect(panel(page)).toContainText("Sample: saved in this browser only.");
    await panel(page).getByRole("searchbox", { name: "Find a page" }).fill("spar");
    await panel(page).getByRole("button", { name: "Pin Parts" }).click();
    await panel(page).getByRole("button", { name: "Unpin Floor view" }).click();
    await done(page);
    const want = ["Home", "Incidents", "Capture a fix", "Find a part", "Parts"];
    await expect(pinned(page)).toHaveText(want);
    await page.reload();
    await ready(page);
    await expect(pinned(page)).toHaveText(want);
    await primary(page).getByRole("searchbox", { name: "Go to…" }).fill("floor view");   // unpinned, still findable
    await expect(primary(page).getByRole("link", { name: "Floor view" })).toBeVisible();
  });

  test("eight pins at most", async ({ page }) => {
    const keys = ["home", "tickets", "my-work", "pm", "machines", "floor", "book", "reports"];     // all open or read-only for maintenance
    await as(page, { pins: keys.map((key) => ({ key })) });
    await page.goto("/");
    await ready(page);
    await open(page);
    await expect(panel(page)).toContainText("Pinned (8 of 8)");
    await expect(panel(page).getByRole("button", { name: "Pin Parts" })).toBeDisabled();
  });

  test("reorder by buttons and by drag; Home stays first", async ({ page }) => {
    await as(page);
    await page.goto("/");
    await ready(page);
    await open(page);
    await panel(page).getByRole("button", { name: "Move Floor view up" }).click();
    await expect(pinned(page)).toHaveText(["Home", "Floor view", "Incidents", "Capture a fix", "Find a part"]);
    await expect(panel(page).getByRole("button", { name: "Move Floor view up" })).toBeDisabled();
    await panel(page).getByRole("button", { name: "Move Floor view down" }).click();
    await expect(pinned(page)).toHaveText(MAINTENANCE);
    await panel(page).locator('[data-pin="select"] [data-drag-handle]').dragTo(panel(page).locator('[data-pin="incidents"]'));
    await expect(pinned(page)).toHaveText(["Home", "Find a part", "Incidents", "Floor view", "Capture a fix"]);
  });

  test("rename for yourself with the original as a hint, headings, and reset to the role's default", async ({ page }) => {
    await as(page);
    await page.goto("/");
    await ready(page);
    await open(page);
    const name = panel(page).getByRole("textbox", { name: "Name for Incidents" });
    await expect(name).toHaveAttribute("maxlength", "24");
    await name.fill("My queue");
    await name.press("Enter");
    await expect(panel(page)).toContainText("Originally Incidents");
    await panel(page).getByRole("textbox", { name: "New heading" }).fill("Daily");
    await panel(page).getByRole("button", { name: "Add heading" }).click();
    await panel(page).getByRole("combobox", { name: "Heading for My queue" }).selectOption("Daily");
    await done(page);
    await expect(primary(page).getByRole("group", { name: "Daily" }).getByRole("link")).toHaveText(["My queue"]);
    await primary(page).getByRole("searchbox", { name: "Go to…" }).fill("incidents");   // still found by its real name
    await expect(primary(page).getByRole("list", { name: "Matching modules" }).getByRole("link")).toHaveText(["My queue"]);
    await primary(page).getByRole("searchbox", { name: "Go to…" }).fill("");
    await open(page);
    await panel(page).getByRole("button", { name: "Reset to my role's default" }).click();
    await done(page);
    await expect(pinned(page)).toHaveText(["Home"]);        // the default is Home only (brief 246)
    await expect(primary(page).locator("[data-nav-group]")).toHaveCount(0);
  });

  test("a plant admin locks a page: it shows a lock, can't be unpinned, never more than three", async ({ page }) => {
    await as(page);
    await page.goto("/");
    await ready(page);
    await open(page);
    await panel(page).getByRole("button", { name: /For everyone at a plant/ }).click();
    for (const [i, label] of ["Reports", "Tickets", "Line book"].entries()) {
      await panel(page).getByRole("checkbox", { name: label }).click();   // saved first, then ticked
      await expect(panel(page)).toContainText(`Locked for everyone (${i + 1} of 3)`);
    }
    await expect(panel(page).getByRole("checkbox", { name: "Parts" })).toBeDisabled();
    await expect(panel(page).getByRole("button", { name: "Unpin Reports" })).toHaveCount(0);
    await expect(panel(page).getByRole("button", { name: "Unpin Tickets" })).toHaveCount(0);
    await done(page);
    await expect(primary(page).getByRole("link", { name: /^Reports\s*, locked/ })).toBeVisible();
    await page.reload();
    await ready(page);
    await expect(primary(page).getByRole("link", { name: /^Line book\s*, locked/ })).toBeVisible();
  });

  test("a role change that removes access hides the pin with a note, and it is not lost", async ({ page }) => {
    const pins = [{ key: "home" }, { key: "settings" }, { key: "tickets" }];
    await as(page, { tenant: LAKESIDE, pins });
    await page.goto("/");
    await ready(page);
    await expect(pinned(page)).toHaveText(["Home", "Tickets"]);
    await expect(primary(page).locator("[data-nav-note]")).toHaveText("1 pinned page is hidden: your role can't open it.");
    await open(page);
    await expect(panel(page).getByRole("button", { name: "Pin Settings" })).toHaveCount(0);
    await panel(page).getByRole("searchbox", { name: "Find a page" }).fill("spares");
    await panel(page).getByRole("button", { name: "Pin Parts" }).click();
    const stored = await page.evaluate((k) => window.localStorage.getItem(k) ?? "", `rl.sidebar.v1:${LAKESIDE}:${ME}`);
    expect(stored).toContain('"settings"');
  });

  test("keyboard only: open, move, unpin, close", async ({ page }) => {
    await as(page);
    await page.goto("/");
    await ready(page);
    await page.getByRole("button", { name: "Customize sidebar" }).focus();
    await page.keyboard.press("Enter");
    await panel(page).getByRole("button", { name: "Move Capture a fix up" }).focus();
    await page.keyboard.press("Enter");
    await panel(page).getByRole("button", { name: "Unpin Find a part" }).focus();
    await page.keyboard.press("Space");
    await page.keyboard.press("Escape");
    await expect(panel(page)).toBeHidden();
    await expect(pinned(page)).toHaveText(["Home", "Incidents", "Capture a fix", "Floor view"]);
  });

  test("Capture in the header and on C opens the sheet, not while typing", async ({ page }) => {
    await as(page);
    await page.goto("/reports");
    await ready(page);
    await expect(page.locator("[data-new-ticket]").filter({ visible: true })).toHaveText(/Capture/);
    await primary(page).getByRole("searchbox", { name: "Go to…" }).press("c");
    await expect(page.getByRole("dialog", { name: "Capture" })).toHaveCount(0);
    await primary(page).getByRole("searchbox", { name: "Go to…" }).fill("");
    await page.getByRole("main").click({ position: { x: 5, y: 5 } });
    await page.keyboard.press("c");
    await expect(page.getByRole("dialog", { name: "Capture" })).toBeVisible();
    await expect(page).toHaveURL(/\/reports$/);
  });

  test("the collapsed rail shows the pins, and All pages widens it", async ({ page }) => {
    await as(page);
    await page.goto("/");
    await ready(page);
    await page.getByRole("button", { name: "Collapse menu" }).click();
    await expect(primary(page).locator("[data-nav-pins]").getByRole("link", { name: "Incidents" })).toBeVisible();
    await primary(page).getByRole("button", { name: /^All pages/ }).click();
    await expect(primary(page).locator('[data-nav-section="area"]').getByRole("link", { name: "Work orders" })).toBeVisible();
  });
});

test.describe("your sidebar @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("the phone menu uses the same pins and customizes full screen", async ({ page }) => {
    await as(page, { pins: [{ key: "home" }, { key: "spares", label: "Shelf" }] });
    await page.goto("/");
    await expect(page.locator("[data-capture-fab]")).toBeVisible();
    await page.getByRole("navigation", { name: "Phone" }).getByRole("button", { name: "More" }).click();
    const drawer = page.getByRole("dialog", { name: "Navigation" });
    await expect(drawer.locator("[data-nav-pins] a")).toHaveText(["Home", "Shelf"]);
    await drawer.getByRole("button", { name: "Customize sidebar" }).click();
    await expect(panel(page)).toBeVisible();
    await expect.poll(async () => (await panel(page).boundingBox())?.width).toBe(390);
    await panel(page).getByRole("searchbox", { name: "Find a page" }).fill("reports");
    await panel(page).getByRole("button", { name: "Pin Reports" }).click();
    await panel(page).getByRole("button", { name: "Move Reports up" }).click();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
    await done(page);
    await page.getByRole("navigation", { name: "Phone" }).getByRole("button", { name: "More" }).click();
    await expect(drawer.locator("[data-nav-pins] a")).toHaveText(["Home", "Reports", "Shelf"]);
  });
});
