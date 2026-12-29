import { expect, test, type Locator, type Page } from "@playwright/test";
import { paint } from "./settle";

/**
 * Briefs 162, 221 and 231: a sidebar people can find things in. Mock project (offline web build).
 * The person's pins on top, then the sections (Me, the department's own, Setup for admins; brief 246), open unless shut by hand (remembered
 * per browser in rl.nav.sections). "Go to…" filters by name; in the collapsed icon rail All pages widens it; on a
 * phone the bottom bar stays and More opens the same sidebar. Pinning itself: your-sidebar.spec.ts.
 *
 * SCREENSHOTS=1 also writes docs/screenshots/162/<name>-<width>.png.
 */

const PERSONA_KEY = "cl.persona.v1";
const SECTIONS_KEY = "rl.nav.sections";
const SHOTS = process.env.SCREENSHOTS === "1";
const shotsDir = "../../docs/screenshots/162";

async function as(page: Page, persona: string, sections?: Record<string, boolean>) {
  await page.addInitScript(([pk, pv, sk, sv]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, pv);
    if (sv) window.localStorage.setItem(sk, sv);
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [PERSONA_KEY, JSON.stringify({ persona, home_line_id: "line-a1" }), SECTIONS_KEY, sections ? JSON.stringify(sections) : ""] as const);
}

const primary = (page: Page) => page.getByRole("navigation", { name: "Primary" });
/** Brief 375: the sections sit under All pages. */
async function openAll(page: Page, within: Locator = primary(page)) {
  const all = within.getByRole("button", { name: /^All pages/ });
  if ((await all.getAttribute("aria-expanded")) === "false") await all.click();
}
const inArea = (page: Page, name: string | RegExp) => primary(page).locator('[data-nav-section="area"]').getByRole("link", { name });
const header = (page: Page, name: string) => primary(page).getByRole("button", { name: new RegExp(`^${name}(\\s*\\d+.*)?$`) });

async function ready(page: Page) {
  await expect(primary(page).locator("[data-nav-persona]")).not.toHaveAttribute("data-nav-persona", "loading");
}

async function shoot(page: Page, name: string) {
  if (!SHOTS) return;
  await page.mouse.move(1200, 10);
  await paint(page);
  await page.screenshot({ path: `${shotsDir}/${name}-${page.viewportSize()?.width}.png` });
}

test.describe("sections @ 1440", () => {
  test("fold shut and open with a click, Enter or Space, and are remembered", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/");
    await ready(page);
    await openAll(page);
    const fold = header(page, "Production");
    await expect(primary(page).locator("[data-nav-section]")).toHaveCount(4);
    await expect(fold).toHaveAttribute("aria-expanded", "true");
    await expect(inArea(page, "Tickets")).toBeVisible();
    await shoot(page, "sections-open");
    await fold.click();
    await expect(inArea(page, "Tickets")).toBeHidden();
    await fold.focus();
    await page.keyboard.press("Enter");
    await expect(fold).toHaveAttribute("aria-expanded", "true");
    await page.keyboard.press("Space");
    await expect(fold).toHaveAttribute("aria-expanded", "false");
    expect(await fold.getAttribute("aria-controls")).toBeTruthy();
    await page.reload();
    await ready(page);
    await expect(header(page, "Production")).toHaveAttribute("aria-expanded", "false");
    const stored = await page.evaluate((k) => JSON.parse(window.localStorage.getItem(k) ?? "{}"), SECTIONS_KEY);
    expect(stored).toMatchObject({ area: false });
  });

  test("shut, a section adds the badges inside it up on the header", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/");
    await ready(page);
    await openAll(page);
    const link = primary(page).getByRole("link", { name: /^My alerts/ });
    await expect(link).toBeVisible();
    const waiting = Number((await link.innerText()).match(/\d+/)?.[0] ?? 0);
    test.skip(waiting === 0, "nothing waiting in the mock");
    await header(page, "Me").click();
    await expect(header(page, "Me")).toHaveAccessibleName(new RegExp(`^Me\\s*${waiting}`));
  });

  test("open when it holds the page, even if it was left shut", async ({ page }) => {
    await as(page, "quality", { area: false });
    await page.goto("/projects");                                  // not one of quality's start entries: only under All pages
    await ready(page);
    await expect(primary(page).getByRole("button", { name: /^All pages/ })).toHaveAttribute("aria-expanded", "true");
    await expect(primary(page).getByRole("link", { name: "Projects" })).toHaveAttribute("aria-current", "page");
  });

  // Brief 246: maintenance's row holds Work orders (one ticket kind) where the others hold Tickets.
  for (const [persona, link, url] of [["engineer", "Tickets", /\/tickets$/], ["maintenance", "Work orders", /\/work-orders$/], ["manager", "Tickets", /\/tickets$/],
    ["quality", "Tickets", /\/tickets$/], ["controls", "Tickets", /\/tickets$/]] as const) {
    test(`Tickets is at most two clicks from any page on a first visit (${persona})`, async ({ page }) => {
      await as(page, persona);
      await page.goto("/reports");
      await ready(page);
      // In the role's start entries: one click. A plant manager finds it under All pages.
      if (persona === "manager") await openAll(page);
      await primary(page).locator(persona === "manager" ? '[data-nav-section="area"]' : "[data-nav-tasks]").getByRole("link", { name: link }).click();
      await expect(page).toHaveURL(url);
    });
  }

  test("Go to… finds Tickets by its old name; / focuses it, Enter opens the first match", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/");
    await ready(page);
    await page.getByRole("main").click({ position: { x: 5, y: 5 } });
    await page.keyboard.press("/");
    const box = primary(page).getByRole("searchbox", { name: "Go to…" });
    await expect(box).toBeFocused();
    await page.keyboard.type("work orders");
    const results = primary(page).getByRole("list", { name: "Matching modules" }).getByRole("link");
    await expect(results).toHaveText(["Tickets", "Work orders"]);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/tickets$/);
    await expect(box).toHaveValue("");
  });

  test("the company owner never sees the 'usually used by' banner (brief 330)", async ({ page }) => {
    await as(page, "engineer");                                 // the sample user owns Acme
    await page.goto("/spares");
    await ready(page);
    await expect(page.getByRole("main").locator("[data-page-purpose], header p").first()).toBeVisible();
    await expect(page.locator("[data-role-banner]")).toHaveCount(0);
  });

  test("a page outside the role still says who usually uses it (brief 183)", async ({ page }) => {
    await as(page, "engineer");
    // In a company where the sample user is a plain member: the owner never gets the banner.
    await page.addInitScript(() => window.localStorage.setItem("cl.active-tenant.v1", "0193a000-0000-7000-8000-0000lakeside"));
    await page.goto("/spares");
    await ready(page);
    await expect(page.locator("[data-role-banner]")).toContainText("usually used by");
    await expect(page.getByRole("main").locator("[data-page-purpose], header p").first()).toBeVisible();   // every header says what the page is for
  });

  test("collapsed rail: the start entries stay, All pages widens the sidebar", async ({ page }) => {
    await as(page, "quality");
    await page.goto("/");
    await ready(page);
    await page.getByRole("button", { name: "Collapse menu" }).click();
    await expect(primary(page).locator("[data-nav-section]").first()).toHaveCount(0);
    await expect(primary(page).getByRole("link", { name: "Tickets" })).toBeVisible();
    const all = primary(page).getByRole("button", { name: /^All pages/ });
    await shoot(page, "rail");
    await all.click();
    await expect(page.getByRole("button", { name: "Collapse menu" })).toBeVisible();
    await expect(all).toHaveAttribute("aria-expanded", "true");
    await expect(inArea(page, "Line book")).toBeVisible();
  });
});

test.describe("sections @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("phone: the bottom bar stays; More opens the same sidebar", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/");
    const bar = page.getByRole("navigation", { name: "Phone" });
    await expect(bar.getByRole("link")).toHaveText(["Home", "Lines", "Incidents"]);
    await bar.getByRole("button", { name: "More" }).click();
    const drawer = page.getByRole("dialog", { name: "Navigation" });
    await openAll(page, drawer);
    await expect(drawer.locator("[data-nav-section]")).toHaveCount(4);
    await shoot(page, "phone-more");
    await drawer.locator("[data-nav-tasks]").getByRole("link", { name: "Tickets" }).click();
    await expect(page).toHaveURL(/\/tickets$/);
    await expect(bar.getByRole("button", { name: "More" })).toHaveAttribute("aria-expanded", "false");   // the drawer closed

    await bar.getByRole("button", { name: "More" }).click();
    await drawer.getByRole("searchbox", { name: "Go to…" }).fill("reports");
    await drawer.getByRole("link", { name: "Reports" }).click();
    await expect(page).toHaveURL(/\/reports$/);
  });
});
