import { expect, test, type Locator, type Page } from "@playwright/test";
import { paint } from "./settle";

/**
 * Brief 375: find your page in seconds. Mock project (offline web build, sample data).
 * Each role does its three commonest tasks from Home in at most three clicks and starts with at most seven entries.
 *
 * SCREENSHOTS=1 also writes docs/screenshots/375/<name>-<width>-<language>.png.
 */
const PERSONA_KEY = "cl.persona.v1";
const TENANT_KEY = "cl.active-tenant.v1";
const ACME = "0193a000-0000-7000-8000-00000000acme";
const LAKESIDE = "0193a000-0000-7000-8000-0000lakeside";
const ME = "00000000-0000-7000-8000-00000000me01";

interface Seed { persona: string; job?: string; /** The company's IT person is an owner or admin. */ admin?: boolean; tenant?: string; pins?: { key: string; label?: string }[] }

async function as(page: Page, { persona, job, admin, tenant = ACME, pins }: Seed) {
  if (admin) await page.addInitScript((v) => window.localStorage.setItem("rl.access.viewer", v), JSON.stringify({ department: persona, level: "individual", admin: true }));
  await page.addInitScript(([pk, p, tk, t, sk, sv]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, p);
    window.localStorage.setItem(tk, t);
    if (sv) window.localStorage.setItem(sk, sv);
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [PERSONA_KEY, JSON.stringify({ persona, job, home_line_id: "line-a1" }), TENANT_KEY, tenant,
    `rl.sidebar.v1:${tenant}:${ME}`, pins ? JSON.stringify({ pins, groups: [] }) : ""] as const);
}

const primary = (page: Page) => page.getByRole("navigation", { name: "Primary" });
/** What the sidebar shows before All pages is opened. */
const startLinks = (page: Page) => primary(page).locator("[data-nav-pins] a, [data-nav-group] a, [data-nav-tasks] a");
const allPages = (page: Page) => primary(page).getByRole("button", { name: /^All pages/ });

async function ready(page: Page) {
  await expect(primary(page).locator("[data-nav-ready]")).toHaveAttribute("data-nav-ready", "true");
  await expect(primary(page).locator("[data-nav-tasks] a").first()).toBeVisible();
}

type Click = (target: Locator) => Promise<void>;
interface Task { name: string; run: (page: Page, click: Click) => Promise<void> }

const entry = (name: string, url: RegExp): Task => ({
  name,
  run: async (page, click) => {
    await click(primary(page).locator("[data-nav-tasks]").getByRole("link", { name: new RegExp(`^${name}`) }));
    await expect(page).toHaveURL(url);
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
  },
});

const logStop: Task = {
  name: "log a stop",
  run: async (page, click) => {
    await click(page.locator("[data-new-ticket]").filter({ visible: true }).first());
    const sheet = page.getByRole("dialog", { name: "Capture" });
    await click(sheet.locator('[data-capture-kind="stop"]'));
    await click(sheet.getByRole("button", { name: "Save stop" }));
    await expect(page.getByTestId("capture-toast")).toBeVisible();
  },
};

const createKey: Task = {
  name: "make an API key",
  run: async (page, click) => {
    await click(primary(page).locator("[data-nav-tasks]").getByRole("link", { name: "Settings" }));
    await click(page.getByRole("navigation", { name: "Settings" }).getByRole("link", { name: /^API keys/ }));
    await click(page.getByRole("main").getByRole("button", { name: "Create API key" }));
    await expect(page.getByRole("dialog", { name: "Create API key" })).toBeVisible();
  },
};

const ROLES: [string, Seed, Task[]][] = [
  ["operator", { persona: "maintenance", job: "operator" },
    [entry("Operator rounds", /\/rounds$/), logStop, entry("Incidents", /\/incidents$/)]],
  ["maintenance", { persona: "maintenance" },
    [entry("My work", /\/my-work$/), entry("Incidents", /\/incidents$/), entry("Spares", /\/spares$/)]],
  ["line owner", { persona: "engineer" },
    [entry("My lines", /\/(my-lines|lines)/), entry("Weekly review", /\/review$/), entry("Tickets", /\/tickets$/)]],
  ["plant manager", { persona: "manager" },
    [entry("Plant", /\/plant/), entry("Weekly review", /\/review$/), entry("Reports", /\/reports$/)]],
  ["IT", { persona: "controls", admin: true },
    [entry("Connect data", /\/add-data$/), entry("Data health", /\/data-health$/), createKey]],
];

for (const [role, seed, tasks] of ROLES) {
  test.describe(role, () => {
    test(`${role}: at most seven entries to start with`, async ({ page }) => {
      await as(page, seed);
      await page.goto("/");
      await ready(page);
      await expect(allPages(page)).toHaveAttribute("aria-expanded", "false");
      expect((await startLinks(page).count()) + 1).toBeLessThanOrEqual(7);
      await expect(primary(page).getByRole("link")).toHaveCount(await startLinks(page).count());   // nothing else shows
    });

    for (const task of tasks) {
      test(`${role}: ${task.name} from Home in three clicks or fewer`, async ({ page }) => {
        await as(page, seed);
        await page.goto("/");
        await ready(page);
        let clicks = 0;
        await task.run(page, async (target) => { clicks += 1; await target.click(); });
        expect(clicks).toBeLessThanOrEqual(3);
      });
    }
  });
}

test("All pages holds everything else, one step away, and the search finds it", async ({ page }) => {
  await as(page, { persona: "maintenance" });
  await page.goto("/");
  await ready(page);
  await expect(primary(page).getByRole("link", { name: "Fault history" })).toBeHidden();
  await allPages(page).click();
  for (const name of ["Fault history", "KPI library", "Fixtures and brackets", "Sourcing", "Voice notes"]) {
    await expect(primary(page).getByRole("link", { name, exact: true }), name).toBeVisible();
  }
  await allPages(page).click();
  await primary(page).getByRole("searchbox", { name: "Go to…" }).fill("fixtures");
  await expect(primary(page).getByRole("link", { name: "Fixtures and brackets" })).toBeVisible();
});

test("keyboard: Go to…, the pins, the start entries, All pages, then what is inside it", async ({ page }) => {
  await as(page, { persona: "maintenance" });
  await page.goto("/");
  await ready(page);
  await primary(page).getByRole("searchbox", { name: "Go to…" }).focus();
  const names = await startLinks(page).allInnerTexts();
  for (const name of names) {
    await page.keyboard.press("Tab");
    await expect(page.locator(":focus")).toContainText(name.split("\n")[0]);
  }
  await page.keyboard.press("Tab");
  await expect(allPages(page)).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(allPages(page)).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("Tab");
  await expect(primary(page).getByRole("button", { name: /^Me/ })).toBeFocused();
});

test("what a person pinned and renamed stays, and another company's menu is its own", async ({ page }) => {
  const pins = ["home", "reports", "spares", "floor"].map((key) => ({ key, ...(key === "spares" ? { label: "Shelf" } : {}) }));
  await as(page, { persona: "maintenance", pins });
  await page.goto("/");
  await ready(page);
  await expect(primary(page).locator("[data-nav-pins] a")).toHaveText(["Home", "Reports", "Shelf", "Floor view"]);
  await expect(primary(page).locator("[data-nav-tasks] a")).toHaveText(["My work", "Work orders"]);
  await page.evaluate(([k, t]) => window.localStorage.setItem(k, t), [TENANT_KEY, LAKESIDE]);
  await page.reload();
  await ready(page);
  await expect(primary(page).locator("[data-nav-pins] a")).toHaveText(["Home"]);
  await expect(primary(page).getByRole("link", { name: "Shelf" })).toHaveCount(0);
});

test("settings are in four groups, ours are gone from the menu and still open by address", async ({ page }) => {
  await page.goto("/settings/team");
  const nav = page.getByRole("navigation", { name: "Settings" });
  await expect(nav.locator("[data-settings-group] > p")).toHaveText(["People", "Your plant", "Connections", "Company"]);
  await expect(nav.getByRole("link").first()).toContainText("Team");
  for (const name of ["References", "Case studies", "Product analytics"]) await expect(nav.getByRole("link", { name: new RegExp(`^${name}`) })).toHaveCount(0);
  for (const path of ["/settings/references", "/settings/case-studies", "/settings/product-analytics"]) {
    await page.goto(path);
    await expect(page.getByRole("main").getByRole("heading").nth(1), path).toBeVisible();
    await expect(page.getByText("This page could not be found"), path).toHaveCount(0);
  }
  await page.goto("/settings/security");
  await page.getByRole("link", { name: "See what is recorded, or turn it off" }).click();
  await expect(page.getByRole("switch", { name: "Record product analytics" })).toBeVisible();
  await page.goto("/admin/pilots");
  await expect(page.getByRole("navigation", { name: "Admin" }).getByRole("link", { name: "Case studies" })).toBeVisible();
});

const ONE_BUTTON = [
  "/", "/settings/api-keys", "/settings/team", "/settings/org", "/settings/lines", "/settings/company", "/settings/developers", "/settings/integrations",
  "/settings/integrations/connections", "/settings/plan", "/settings/loss-tree", "/settings/kpis", "/settings/notifications", "/tickets", "/work-orders",
  "/incidents", "/projects", "/reports", "/spares", "/machines", "/sourcing", "/cad", "/goals", "/book", "/plant", "/departments", "/my-work", "/add-data",
  "/installed-base", "/hmi", "/use-cases", "/walkdown", "/alerts", "/review", "/team", "/lines/line-a1", "/lines/line-a1/work", "/lines/line-a1/pm",
];

test("no page has the same main button twice", async ({ page }) => {
  test.setTimeout(180_000);
  const twice: string[] = [];
  for (const path of ONE_BUTTON) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
    await expect(page.locator('main [aria-busy="true"]')).toHaveCount(0);
    await paint(page);
    // A row's own action (Confirm on each item) and a chosen option of a switch are not the page's main button.
    const names = await page.locator("main :is(button, a).bg-accent").filter({ visible: true })
      .evaluateAll((els) => els.filter((e) => !e.closest("li, tr, article, [aria-pressed]")).map((e) => (e as HTMLElement).innerText));
    const seen = names.map((n) => n.trim().replace(/\s+/g, " ")).filter((n) => /[a-z]/i.test(n));
    for (const n of new Set(seen)) if (seen.filter((x) => x === n).length > 1) twice.push(`${path}: ${n}`);
  }
  expect(twice).toEqual([]);
});

/** The boxes of every visible text and control that `selector`'s box overlaps. */
async function covered(page: Page, selector: string): Promise<string[]> {
  return page.evaluate((sel) => {
    const own = document.querySelector(sel)!;
    const a = own.getBoundingClientRect();
    const hits: string[] = [];
    for (const el of document.querySelectorAll<HTMLElement>("a, button, input, select, textarea, h1, h2, h3, p, li, label, td, th")) {
      if (own === el || own.contains(el) || el.contains(own) || el.closest(".sr-only, [inert]")) continue;
      const b = el.getBoundingClientRect();
      if (!b.width || !b.height || getComputedStyle(el).visibility === "hidden") continue;
      if (a.left >= b.right || b.left >= a.right || a.top >= b.bottom || b.top >= a.bottom) continue;
      // Only what is really on screen: something the top bar or the bottom bar already hides does not count.
      const x = (Math.max(a.left, b.left) + Math.min(a.right, b.right)) / 2, y = (Math.max(a.top, b.top) + Math.min(a.bottom, b.bottom)) / 2;
      const top = document.elementsFromPoint(x, y).find((e) => !own.contains(e));
      const bar = top?.closest("header[data-shell-chrome], nav[data-shell-chrome]");
      if (top && (el === top || el.contains(top)) && (!bar || bar.contains(el))) hits.push((el.textContent ?? el.tagName).trim().slice(0, 40));
    }
    return hits;
  }, selector);
}

test.describe("@ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("the sample label and the round capture button cover no text and no button", async ({ page }) => {
    await as(page, { persona: "maintenance" });
    for (const path of ["/", "/settings/api-keys", "/tickets", "/spares", "/lines/line-a1"]) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
      const fab = page.getByRole("navigation", { name: "Phone" }).getByRole("button", { name: "Capture" });
      await expect(fab).toBeVisible();
      for (const at of [0, 400, 100_000]) {
        await page.evaluate((y) => window.scrollTo(0, y), at);
        await paint(page);
        expect(await covered(page, '[data-testid="sample-plant-badge"]'), `${path} label at ${at}`).toEqual([]);
        expect(await covered(page, "[data-capture-fab]"), `${path} button at ${at}`).toEqual([]);
      }
    }
    await page.getByRole("navigation", { name: "Phone" }).getByRole("button", { name: "Capture" }).click();
    await expect(page.getByRole("dialog", { name: "Capture" })).toBeVisible();
  });
});

test.describe("pictures", () => {
  test.skip(process.env.SCREENSHOTS !== "1", "SCREENSHOTS=1 to take them");
  const shots = "../../docs/screenshots/375";
  for (const lang of ["en", "es"]) {
    for (const width of [390, 768, 1440]) {
      test(`${lang} ${width}`, async ({ page }) => {
        test.setTimeout(120_000);
        await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
        await page.addInitScript((l) => window.localStorage.setItem("rl.locale", l), lang);
        await as(page, { persona: "maintenance", admin: true });   // an admin, so Settings and Admin are there to be seen
        for (const [name, path] of [["menu", "/"], ["settings", "/settings/team"], ["api-keys", "/settings/api-keys"], ["security", "/settings/security"], ["admin", "/admin/pilots"]]) {
          await page.goto(path);
          await expect(page.getByRole("heading").first()).toBeVisible();
          await page.waitForLoadState("networkidle");
          if (name === "menu" && width === 390) {
            await page.locator('nav [aria-controls="nav-drawer"]').click();
            await expect.poll(async () => (await page.locator("#nav-drawer").boundingBox())?.x).toBe(0);
          }
          await paint(page);
          await page.screenshot({ path: `${shots}/${name}-${width}-${lang}.png` });
          if (name === "menu") {
            await page.getByRole("button", { name: /^(All pages|Todas las páginas)/ }).filter({ visible: true }).click();
            await paint(page);
            await page.screenshot({ path: `${shots}/all-pages-${width}-${lang}.png` });
          }
        }
      });
    }
  }
});
