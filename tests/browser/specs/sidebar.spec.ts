import { expect, test, type Page } from "@playwright/test";

/**
 * Briefs 162 and 221: a sidebar people can find things in. Mock project (offline web build).
 * The person's pins on top, every other page under one "More tools" fold (shut by default, open when it holds the page,
 * remembered per browser in rl.nav.sections). "Go to…" filters by name; the collapsed icon rail has one More tools
 * flyout; on a phone the bottom bar stays and More opens the same sidebar. Pinning itself: your-sidebar.spec.ts.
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

test.describe("More tools @ 1440", () => {
  test("folds open and shut with a click, Enter or Space, and is remembered", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/");
    await ready(page);
    const fold = header(page, "More tools");
    await expect(primary(page).locator("button[aria-expanded]")).toHaveCount(1);
    await expect(fold).toHaveAttribute("aria-expanded", "false");
    await expect(primary(page).getByRole("link", { name: "Spares" })).toBeHidden();
    await fold.click();
    await expect(primary(page).getByRole("link", { name: "Spares" })).toBeVisible();
    await shoot(page, "sections-open");
    await fold.focus();
    await page.keyboard.press("Enter");
    await expect(fold).toHaveAttribute("aria-expanded", "false");
    await page.keyboard.press("Space");
    await expect(fold).toHaveAttribute("aria-expanded", "true");
    const controls = await fold.getAttribute("aria-controls");
    expect(controls).toBeTruthy();
    await page.reload();
    await ready(page);
    await expect(header(page, "More tools")).toHaveAttribute("aria-expanded", "true");
    const stored = await page.evaluate((k) => JSON.parse(window.localStorage.getItem(k) ?? "{}"), SECTIONS_KEY);
    expect(stored).toMatchObject({ more: true });
  });

  test("shut, it adds the badges inside it up on the header", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/");
    await ready(page);
    await header(page, "More tools").click();
    const nums = async (re: RegExp) => Number((await primary(page).getByRole("link", { name: re }).innerText()).match(/\d+/)?.[0] ?? 0);
    const review = await nums(/^Review/);
    const alerts = await nums(/^Alerts/);
    test.skip(review + alerts === 0, "nothing waiting in the mock");
    await header(page, "More tools").click();
    await expect(header(page, "More tools")).toHaveAccessibleName(new RegExp(`^More tools\\s*${review + alerts}`));
  });

  test("open when it holds the page, even if it was left shut", async ({ page }) => {
    await as(page, "engineer", { more: false });
    await page.goto("/spares");
    await ready(page);
    await expect(header(page, "More tools")).toHaveAttribute("aria-expanded", "true");
    await expect(primary(page).getByRole("link", { name: "Spares" })).toHaveAttribute("aria-current", "page");
  });

  for (const persona of ["engineer", "maintenance", "manager", "quality", "controls"]) {
    test(`Tickets is one click from Home on a first visit (${persona})`, async ({ page }) => {
      await as(page, persona);
      await page.goto("/reports");
      await ready(page);
      await primary(page).getByRole("link", { name: "Tickets" }).click();
      await expect(page).toHaveURL(/\/tickets$/);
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
    await expect(results).toHaveText(["Tickets"]);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/tickets$/);
    await expect(box).toHaveValue("");
  });

  test("a page outside the role is under More tools and still says who usually uses it (brief 183)", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/roi");
    await ready(page);
    await expect(primary(page).getByRole("link", { name: "ROI" })).toHaveAttribute("aria-current", "page");
    await expect(page.locator("[data-role-banner]")).toContainText("usually used by");
    await expect(page.getByRole("main").locator("[data-page-purpose], header p").first()).toBeVisible();   // every header says what the page is for
  });

  test("collapsed rail: a More tools flyout, Escape closes it", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/");
    await ready(page);
    await page.getByRole("button", { name: "Collapse menu" }).click();
    const rail = primary(page).getByRole("list", { name: "Sections" });
    await expect(rail.getByRole("button")).toHaveCount(1);
    const fold = rail.getByRole("button", { name: /^More tools/ });
    await fold.click();
    const fly = primary(page).getByRole("group", { name: "More tools modules" });
    // labels are shown, not only read out
    const label = await fly.getByText("Spares", { exact: true }).boundingBox();
    expect(label?.width ?? 0).toBeGreaterThan(30);
    await shoot(page, "rail-flyout");
    await page.keyboard.press("Escape");
    await expect(fly).toBeHidden();
    await expect(fold).toBeFocused();
    await fold.click();
    await fly.getByRole("link", { name: "Spares" }).click();
    await expect(page).toHaveURL(/\/spares$/);
    await expect(fly).toBeHidden();
    await expect(fold).toHaveAttribute("aria-expanded", "false");
    await page.getByRole("button", { name: "Expand menu" }).click();
  });
});

test.describe("More tools @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("phone: the bottom bar stays; More opens the same sidebar, More tools folded", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/");
    const bar = page.getByRole("navigation", { name: "Phone" });
    await expect(bar.getByRole("link")).toHaveText(["Home", "Lines", "Incidents"]);
    await bar.getByRole("button", { name: "More" }).click();
    const drawer = page.getByRole("dialog", { name: "Navigation" });
    const fold = drawer.getByRole("button", { name: /^More tools/ });
    await expect(fold).toHaveAttribute("aria-expanded", "false");   // on Home: folded
    await shoot(page, "phone-more");
    await drawer.getByRole("link", { name: "Tickets" }).click();
    await expect(page).toHaveURL(/\/tickets$/);
    await expect(bar.getByRole("button", { name: "More" })).toHaveAttribute("aria-expanded", "false");   // the drawer closed

    await bar.getByRole("button", { name: "More" }).click();
    await drawer.getByRole("searchbox", { name: "Go to…" }).fill("reports");
    await drawer.getByRole("link", { name: "Reports" }).click();
    await expect(page).toHaveURL(/\/reports$/);
  });
});
