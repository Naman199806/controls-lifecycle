import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 162: a sidebar people can find things in. Mock project (offline web build).
 * Home on top, then My line · Fix · Improve · Parts · Data & setup · More tools (shut by default), each folding open with a chevron; the
 * section holding the page is always open; open/shut is remembered per browser (localStorage rl.nav.sections).
 * "Go to…" filters modules by name; the collapsed icon rail opens one flyout per section; on a phone the bottom
 * bar stays and More opens the same sections, folded.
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
const header = (page: Page, name: string) => primary(page).getByRole("button", { name: new RegExp(`^${name}`) });

async function ready(page: Page) {
  await expect(primary(page).locator("[data-nav-persona]")).not.toHaveAttribute("data-nav-persona", "loading");
}

async function shoot(page: Page, name: string) {
  if (!SHOTS) return;
  await page.mouse.move(1200, 10);
  await page.waitForTimeout(200);
  await page.screenshot({ path: `${shotsDir}/${name}-${page.viewportSize()?.width}.png` });
}

test.describe("sidebar sections @ 1440", () => {
  test("sections fold open and shut with a click, Enter or Space, and are remembered", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/");
    await ready(page);
    // line owner, first visit: My line, Fix and Improve open; the demo user is also an admin, so Data & setup too; More tools stays shut
    for (const [name, open] of [["My line", "true"], ["Fix", "true"], ["Improve", "true"], ["Parts", "false"], ["Data & setup", "true"], ["More tools", "false"]]) {
      await expect(header(page, name)).toHaveAttribute("aria-expanded", open);
    }
    await shoot(page, "sections-open");

    await header(page, "Parts").click();
    await expect(header(page, "Parts")).toHaveAttribute("aria-expanded", "true");
    await expect(primary(page).getByRole("link", { name: "Installed base" })).toBeVisible();
    await header(page, "My line").click();
    await expect(primary(page).getByRole("link", { name: "Machines" })).toBeHidden();

    await header(page, "Data & setup").focus();
    await page.keyboard.press("Enter");
    await expect(header(page, "Data & setup")).toHaveAttribute("aria-expanded", "false");
    await page.keyboard.press("Space");
    await expect(header(page, "Data & setup")).toHaveAttribute("aria-expanded", "true");
    await page.keyboard.press("Enter");
    await expect(header(page, "Data & setup")).toHaveAttribute("aria-expanded", "false");
    const controls = await header(page, "Data & setup").getAttribute("aria-controls");
    expect(controls).toBeTruthy();
    await expect(page.locator(`[id="${controls}"]`)).toBeHidden();

    await page.reload();
    await ready(page);
    await expect(header(page, "Parts")).toHaveAttribute("aria-expanded", "true");
    await expect(header(page, "My line")).toHaveAttribute("aria-expanded", "false");
    const stored = await page.evaluate((k) => JSON.parse(window.localStorage.getItem(k) ?? "{}"), SECTIONS_KEY);
    expect(stored).toMatchObject({ parts: true, plant: false, data: false });

    for (const name of ["Fix", "Improve", "Parts"]) await header(page, name).click();
    await shoot(page, "sections-shut");
  });

  test("a shut section adds its badges up on the header", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/");
    await ready(page);
    const nums = async (re: RegExp) => Number((await primary(page).getByRole("link", { name: re }).innerText()).match(/\d+/)?.[0] ?? 0);
    const review = await nums(/^Review/);
    const alerts = await nums(/^Alerts/);
    test.skip(review + alerts === 0, "nothing waiting in the mock");
    await header(page, "Improve").click();
    await expect(header(page, "Improve")).toHaveAccessibleName(new RegExp(`^Improve\\s*${review + alerts}`));
  });

  test("the section holding the page is open even when it was left shut", async ({ page }) => {
    await as(page, "engineer", { maintenance: false, plant: false });
    await page.goto("/work-orders/stops");
    await ready(page);
    await expect(header(page, "Fix")).toHaveAttribute("aria-expanded", "true");
    await expect(primary(page).getByRole("link", { name: "Work orders" })).toHaveAttribute("aria-current", "page");
    await expect(header(page, "My line")).toHaveAttribute("aria-expanded", "false");
  });

  for (const persona of ["engineer", "manager", "maintenance"]) {
    test(`Work orders is one click from Home on a first visit (${persona})`, async ({ page }) => {
      await as(page, persona);
      await page.goto("/");
      await ready(page);
      await expect(header(page, "Fix")).toHaveAttribute("aria-expanded", "true");
      await primary(page).getByRole("link", { name: "Work orders" }).click();
      await expect(page).toHaveURL(/\/work-orders$/);
    });
  }

  test("Go to… finds Work orders; / focuses it, Enter opens the first match", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/");
    await ready(page);
    await page.getByRole("main").click({ position: { x: 5, y: 5 } });
    await page.keyboard.press("/");
    const box = primary(page).getByRole("searchbox", { name: "Go to…" });
    await expect(box).toBeFocused();
    await page.keyboard.type("work");
    const results = primary(page).getByRole("list", { name: "Matching modules" }).getByRole("link");
    await expect(results.first()).toHaveText("Work orders");
    await expect(results).toHaveText(["Work orders", "My work"]);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/work-orders$/);
    await expect(box).toHaveValue("");
    await expect(header(page, "Fix")).toHaveAttribute("aria-expanded", "true");
  });

  test("More tools is shut by default, holds the rarely used modules, and Go to… still finds them (brief 178)", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/");
    await ready(page);
    await expect(header(page, "More tools")).toHaveAttribute("aria-expanded", "false");
    await expect(primary(page).getByRole("link", { name: "ROI" })).toBeHidden();
    await header(page, "More tools").click();
    for (const name of ["HMI screens", "Voice notes", "Use cases", "ROI", "Fixtures and brackets", "Move from another system"]) {
      await expect(primary(page).getByRole("link", { name })).toBeVisible();
    }
    await header(page, "More tools").click();
    await primary(page).getByRole("searchbox", { name: "Go to…" }).fill("roi");
    await primary(page).getByRole("list", { name: "Matching modules" }).getByRole("link", { name: "ROI" }).click();
    await expect(page).toHaveURL(/\/roi$/);
    await expect(header(page, "More tools")).toHaveAttribute("aria-expanded", "true");   // the page's own section opens
    await expect(page.getByRole("main").locator("[data-page-purpose], header p").first()).toBeVisible();   // every header says what the page is for
  });

  test("collapsed rail: one icon per section, a flyout with its modules, Escape closes it", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/");
    await ready(page);
    await page.getByRole("button", { name: "Collapse menu" }).click();
    const rail = primary(page).getByRole("list", { name: "Sections" });
    await expect(rail.getByRole("button")).toHaveCount(6);
    const maint = rail.getByRole("button", { name: /^Fix/ });
    await maint.click();
    const fly = primary(page).getByRole("group", { name: "Fix modules" });
    await expect(fly.getByRole("link")).toHaveText(["Work orders", "Incidents", "My work", "Capture a fix"]);
    // labels are shown, not only read out
    const label = await fly.getByText("Work orders", { exact: true }).boundingBox();
    expect(label?.width ?? 0).toBeGreaterThan(40);
    await shoot(page, "rail-flyout");
    await page.keyboard.press("Escape");
    await expect(fly).toBeHidden();
    await expect(maint).toBeFocused();
    await maint.click();
    await fly.getByRole("link", { name: "Work orders" }).click();
    await expect(page).toHaveURL(/\/work-orders$/);
    await expect(fly).toBeHidden();
    await expect(maint).toHaveAttribute("aria-expanded", "false");
    await page.getByRole("button", { name: "Expand menu" }).click();
  });
});

test.describe("sidebar sections @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("phone: the bottom bar stays; More opens the same sections, folded", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/");
    const bar = page.getByRole("navigation", { name: "Phone" });
    await expect(bar.getByRole("link")).toHaveText(["Home", "Lines", "Incidents"]);
    await bar.getByRole("button", { name: "More" }).click();
    const drawer = page.getByRole("dialog", { name: "Navigation" });
    const heads = drawer.locator("[data-nav-section] > button[aria-expanded]");
    await expect(heads).toHaveCount(6);
    await expect(drawer.locator('[data-nav-section] > button[aria-expanded="true"]')).toHaveCount(0);   // on Home: all folded
    await shoot(page, "phone-more");
    await drawer.getByRole("button", { name: /^Fix/ }).click();
    await drawer.getByRole("link", { name: "Work orders" }).click();
    await expect(page).toHaveURL(/\/work-orders$/);
    await expect(bar.getByRole("button", { name: "More" })).toHaveAttribute("aria-expanded", "false");   // the drawer closed

    await bar.getByRole("button", { name: "More" }).click();
    await expect(drawer.getByRole("button", { name: /^Fix/ })).toHaveAttribute("aria-expanded", "true");
    await drawer.getByRole("searchbox", { name: "Go to…" }).fill("roi");
    await drawer.getByRole("link", { name: "ROI" }).click();
    await expect(page).toHaveURL(/\/roi$/);
  });
});
