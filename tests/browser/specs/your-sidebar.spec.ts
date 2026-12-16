import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 221: your sidebar. Mock project (offline web build: preferences live in this browser, labelled sample).
 * Role defaults, pin / unpin, reorder by drag and by buttons, rename, headings, reset, a plant admin's lock, a role
 * change hiding a pin, the phone, the keyboard, and New ticket.
 * The demo user is an owner of Acme Plastics and a plain member of Lakeside Bottling (no admin pages there).
 */

const PERSONA_KEY = "cl.persona.v1";
const TENANT_KEY = "cl.active-tenant.v1";
const ACME = "0193a000-0000-7000-8000-00000000acme";
const LAKESIDE = "0193a000-0000-7000-8000-0000lakeside";
const ME = "00000000-0000-7000-8000-00000000me01";

interface Seed { persona?: string; tenant?: string; pins?: { key: string; label?: string }[] }

async function as(page: Page, { persona = "maintenance", tenant = ACME, pins }: Seed = {}) {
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
const more = (page: Page) => primary(page).getByRole("button", { name: /^More tools/ });

async function ready(page: Page) {
  await expect(primary(page).locator("[data-nav-ready]")).toHaveAttribute("data-nav-ready", "true");
}

async function open(page: Page) {
  await page.getByRole("button", { name: "Customize sidebar" }).click();
  await expect(panel(page)).toBeVisible();
}

const done = (page: Page) => panel(page).getByRole("button", { name: "Done" }).click();
const MAINTENANCE = ["Home", "My work", "Tickets", "PM", "Machines", "Floor view", "Settings"];

test.describe("your sidebar @ 1440", () => {
  const DEFAULTS: [string, string[]][] = [
    ["engineer", ["Home", "My line", "Tickets", "Projects", "Line book", "Weekly review"]],
    ["maintenance", ["Home", "My work", "Tickets", "PM", "Machines", "Floor view"]],
    ["quality", ["Home", "Tickets", "Operator rounds", "Line book", "Reports"]],
    ["controls", ["Home", "Tickets", "Connect data", "Data health", "What changed"]],
    ["manager", ["Home", "Plant overview", "Weekly review", "Projects", "Tickets"]],
  ];
  for (const [persona, labels] of DEFAULTS) {
    test(`${persona}: starts with its role's pins (admins also Settings), the rest under More tools`, async ({ page }) => {
      await as(page, { persona });
      await page.goto("/reports");
      await ready(page);
      await expect(pinned(page)).toHaveText([...labels, "Settings"]);
      await expect(more(page)).toBeVisible();
    });
  }

  test("Tickets and Projects are one click; /work-orders lights Tickets", async ({ page }) => {
    await as(page, { persona: "engineer" });
    await page.goto("/");
    await ready(page);
    await expect(more(page)).toHaveAttribute("aria-expanded", "false");
    await primary(page).getByRole("link", { name: "Tickets" }).click();
    await expect(page).toHaveURL(/\/tickets$/);
    await primary(page).getByRole("link", { name: "Projects" }).click();
    await expect(page).toHaveURL(/\/projects$/);
    await page.goto("/work-orders");
    await ready(page);
    await expect(primary(page).getByRole("link", { name: "Tickets" })).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Work orders");
  });

  test("pin and unpin, kept after a reload, labelled sample", async ({ page }) => {
    await as(page);
    await page.goto("/");
    await ready(page);
    await open(page);
    await expect(panel(page)).toContainText("Sample: saved in this browser only.");
    await panel(page).getByRole("searchbox", { name: "Find a page" }).fill("spar");
    await panel(page).getByRole("button", { name: "Pin Spares" }).click();
    await panel(page).getByRole("button", { name: "Unpin Floor view" }).click();
    await done(page);
    const want = ["Home", "My work", "Tickets", "PM", "Machines", "Settings", "Spares"];
    await expect(pinned(page)).toHaveText(want);
    await page.reload();
    await ready(page);
    await expect(pinned(page)).toHaveText(want);
    await more(page).click();
    await expect(primary(page).getByRole("link", { name: "Floor view" })).toBeVisible();
  });

  test("twelve pins at most", async ({ page }) => {
    const keys = ["home", "tickets", "my-work", "pm", "machines", "floor", "book", "reports", "spares", "alerts", "incidents", "voice"];
    await as(page, { pins: keys.map((key) => ({ key })) });
    await page.goto("/");
    await ready(page);
    await open(page);
    await expect(panel(page)).toContainText("Pinned (12 of 12)");
    await expect(panel(page).getByRole("button", { name: "Pin ROI" })).toBeDisabled();
  });

  test("reorder by buttons and by drag; Home stays first", async ({ page }) => {
    await as(page);
    await page.goto("/");
    await ready(page);
    await open(page);
    await panel(page).getByRole("button", { name: "Move Tickets up" }).click();
    await expect(pinned(page)).toHaveText(["Home", "Tickets", "My work", "PM", "Machines", "Floor view", "Settings"]);
    await expect(panel(page).getByRole("button", { name: "Move Tickets up" })).toBeDisabled();
    await panel(page).getByRole("button", { name: "Move Tickets down" }).click();
    await expect(pinned(page)).toHaveText(MAINTENANCE);
    await panel(page).locator('[data-pin="floor"] [data-drag-handle]').dragTo(panel(page).locator('[data-pin="my-work"]'));
    await expect(pinned(page)).toHaveText(["Home", "Floor view", "My work", "Tickets", "PM", "Machines", "Settings"]);
  });

  test("rename for yourself with the original as a hint, headings, and reset to the role's default", async ({ page }) => {
    await as(page);
    await page.goto("/");
    await ready(page);
    await open(page);
    const name = panel(page).getByRole("textbox", { name: "Name for Tickets" });
    await expect(name).toHaveAttribute("maxlength", "24");
    await name.fill("My queue");
    await name.press("Enter");
    await expect(panel(page)).toContainText("Originally Tickets");
    await panel(page).getByRole("textbox", { name: "New heading" }).fill("Daily");
    await panel(page).getByRole("button", { name: "Add heading" }).click();
    await panel(page).getByRole("combobox", { name: "Heading for My queue" }).selectOption("Daily");
    await done(page);
    await expect(primary(page).getByRole("group", { name: "Daily" }).getByRole("link")).toHaveText(["My queue"]);
    await primary(page).getByRole("searchbox", { name: "Go to…" }).fill("tickets");   // still found by its real name
    await expect(primary(page).getByRole("list", { name: "Matching modules" }).getByRole("link")).toHaveText(["My queue"]);
    await primary(page).getByRole("searchbox", { name: "Go to…" }).fill("");
    await open(page);
    await panel(page).getByRole("button", { name: "Reset to my role's default" }).click();
    await done(page);
    await expect(pinned(page)).toHaveText(MAINTENANCE);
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
    await expect(panel(page).getByRole("checkbox", { name: "Spares" })).toBeDisabled();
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
    await panel(page).getByRole("button", { name: "Pin Spares" }).click();
    const stored = await page.evaluate((k) => window.localStorage.getItem(k) ?? "", `rl.sidebar.v1:${LAKESIDE}:${ME}`);
    expect(stored).toContain('"settings"');
  });

  test("keyboard only: open, move, unpin, close", async ({ page }) => {
    await as(page);
    await page.goto("/");
    await ready(page);
    await page.getByRole("button", { name: "Customize sidebar" }).focus();
    await page.keyboard.press("Enter");
    await panel(page).getByRole("button", { name: "Move PM up" }).focus();
    await page.keyboard.press("Enter");
    await panel(page).getByRole("button", { name: "Unpin Machines" }).focus();
    await page.keyboard.press("Space");
    await page.keyboard.press("Escape");
    await expect(panel(page)).toBeHidden();
    await expect(pinned(page)).toHaveText(["Home", "My work", "PM", "Tickets", "Floor view", "Settings"]);
  });

  test("New ticket in the header and on C, not while typing", async ({ page }) => {
    await as(page);
    await page.goto("/reports");
    await ready(page);
    await expect(page.locator("[data-new-ticket]").filter({ visible: true })).toHaveAttribute("href", "/tickets/new");
    await primary(page).getByRole("searchbox", { name: "Go to…" }).press("c");
    await expect(page).toHaveURL(/\/reports$/);
    await primary(page).getByRole("searchbox", { name: "Go to…" }).fill("");
    await page.getByRole("main").click({ position: { x: 5, y: 5 } });
    await page.keyboard.press("c");
    await expect(page).toHaveURL(/\/tickets\/new$/);
  });

  test("the collapsed rail shows the pins and one More tools flyout", async ({ page }) => {
    await as(page);
    await page.goto("/");
    await ready(page);
    await page.getByRole("button", { name: "Collapse menu" }).click();
    await expect(primary(page).getByRole("link", { name: "Tickets" })).toBeVisible();
    await primary(page).getByRole("list", { name: "Sections" }).getByRole("button", { name: /^More tools/ }).click();
    await expect(primary(page).getByRole("group", { name: "More tools modules" }).getByRole("link", { name: "Spares" })).toBeVisible();
  });
});

test.describe("your sidebar @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("the phone menu uses the same pins and customizes full screen", async ({ page }) => {
    await as(page, { pins: [{ key: "home" }, { key: "spares", label: "Shelf" }] });
    await page.goto("/");
    await expect(page.getByRole("banner").locator("[data-new-ticket]")).toBeVisible();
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
