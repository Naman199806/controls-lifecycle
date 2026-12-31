import { expect, test, type Browser, type Page } from "@playwright/test";
import { readdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { ALLOWED_REFUSALS } from "./walk-allowed";
import { api, plantAndLines, who, OWNER, type Api } from "./people";

/**
 * Brief 386: a page asks only for what the person may see. Every page of the app is opened as each role and every
 * answer of 401, 403 or 404 from the API is written down (tests/stack/out/role-walk.json). Any one that is not in
 * walk-allowed.ts, with its reason, fails the test. Public pages with a token in the address are brief 384's
 * (z-public-pages). Synthetic people and sample records only.
 *
 * Runs in CI's `role-walk` job (STACK_WALK=1): seven roles through every page take longer than the stack job may.
 */
const API = process.env.STACK_API_URL ?? "http://127.0.0.1:8166";
const AUTH = process.env.STACK_AUTH_URL ?? "http://127.0.0.1:9166";
const WEB = process.env.STACK_WEB_URL ?? "http://localhost:3166";
const AT_ONCE = Number(process.env.WALK_AT_ONCE ?? (process.env.CI ? 4 : 2));
const APP = path.resolve(__dirname, "../../../../apps/web/app");
const DOMAIN = "lakeside-bottling.example";

const ROLES: [role: string, email: () => string][] = [
  ["operator", () => `walk.operator@${DOMAIN}`],
  ["technician", () => who("maintenance").email],
  ["engineer", () => who("production").email],
  ["manager", () => who("plant_leadership").email],
  ["quality", () => who("quality").email],
  ["owner", () => OWNER],
  ["partner", () => `walk.partner@${DOMAIN}`],
];

/** Opened by a token in the address, or before sign-in: z-public-pages walks these with nobody signed in. */
const TOKEN_PAGES = /^\/(invite|embed\/(line|machine|scan)|screen|hmi\/\[|it-review\/\[|tickets\/(board|guest)|floor\/t|trust\/status|login)/;

function routes(dir = APP, at = ""): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? routes(path.join(dir, e.name), /^\(.*\)$/.test(e.name) ? at : `${at}/${e.name}`) : e.name === "page.tsx" ? [at || "/"] : []);
}

const first = async (a: Api, url: string, pick: (row: any) => unknown = (r) => r.id): Promise<string | undefined> => {
  const got = await a.get(url);
  if (got.status !== 200) return undefined;
  const list = Array.isArray(got.body) ? got.body : got.body.items ?? got.body.tickets ?? got.body.teams ?? got.body.pages ?? [];
  const v = list.length ? pick(list[0]) : undefined;
  return v === undefined || v === null ? undefined : String(v);
};

/** Real sample records for the addresses that name one. A route whose record the seed has none of is left out. */
async function addresses(): Promise<{ paths: string[]; skipped: string[] }> {
  const a = await api("owner");
  const { plantId, lines } = await plantAndLines(a);
  const line = lines[0].id;
  const machine = await first(a, `/lines/${line}/machines`);
  const person = who("maintenance").user_id;
  const department = String(((await a.get("/access/me")).body.department_ids && Object.entries((await a.get("/access/me")).body.department_ids).find(([, k]) => k === "quality")?.[0]) ?? "quality");
  const device = await first(a, "/installed-devices");
  const book = String((await a.get(`/lines/${line}/book`)).body?.id ?? "") || undefined;
  const ids: [RegExp, string | undefined][] = [
    [/^\/lines\/\[id\]\/projects\/\[projectId\]/, await first(a, `/lines/${line}/projects`)],
    [/^\/lines\/\[id\]\/changes\/\[mocId\]/, await first(a, `/lines/${line}/moc`)],
    [/^\/lines\/\[id\]\/sops\/\[sopId\]/, await first(a, `/lines/${line}/sops`)],
    [/^\/projects\/\[/, await first(a, `/plants/${plantId}/projects`)],
    [/^\/tickets\/teams\/\[team\]/, await first(a, `/plants/${plantId}/routing`)],
    [/^\/tickets\/scan\//, machine],
    [/^\/tickets\/\[/, await first(a, `/plants/${plantId}/tickets`)],
    [/^\/incidents\/\[/, await first(a, "/incidents")],
    [/^\/work-orders\/devices\//, device],
    [/^\/devices\//, device],
    [/^\/book\/\[pageId\]/, book],
    [/^\/cad\/\[/, await first(a, "/cad/parts")],
    [/^\/migrate\/\[/, await first(a, "/migration/projects")],
    [/^\/sourcing\/\[/, await first(a, "/sourcing/rfqs")],
    [/^\/use-cases\/\[/, await first(a, "/use-cases", (r) => r.key ?? r.id)],
    [/^\/settings\/kpis\/\[/, "oee"],
    [/^\/add-data\/source\//, "historian"],
    [/^\/plants?\/\[/, plantId],
    [/^\/departments\/\[/, department],
    [/^\/(people|team)\/\[/, person],
    [/^\/voice\/\[/, line],
    [/^\/reports\/\[scope\]/, line],
    [/^\/machines\/\[/, machine],
    [/^\/lines\/\[id\](?!.*\[(?!id\]))/, line],
    [/^\/my-lines\/\[/, line],
  ];
  const paths: string[] = [], skipped: string[] = [];
  for (const route of routes().sort()) {
    if (TOKEN_PAGES.test(route)) continue;
    if (!route.includes("[")) { paths.push(route); continue; }
    const hit = ids.find(([rx]) => rx.test(route));
    if (!hit?.[1]) { skipped.push(route); continue; }
    const id = hit[1];
    paths.push(route.replace("[scope]", "line").replace("[id]", route.startsWith("/lines/[id]") ? line : id)
      .replace(/\[[^\]]+\]/, id));
  }
  // The hubs keep their parts behind tabs in the address.
  for (const [hub, tabs] of [[`/plant/${plantId}`, ["lines", "departments", "goals", "people", "health"]],
    ["/company", ["lines", "departments", "goals", "people", "health"]],
    [`/departments/${department}`, ["lines", "queue", "goals", "people"]]] as const)
    for (const tab of tabs) paths.push(`${hub}?tab=${tab}`);
  return { paths, skipped };
}

/** The address without what changes from run to run, so one line of the list covers one part. */
const template = (p: string) => p.split("?")[0]
  .replace(/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/g, "{id}");

export type Refusal = { role: string; page: string; status: number; method: string; path: string };

async function signIn(browser: Browser, email: string) {
  const context = await browser.newContext({ baseURL: WEB });
  const page = await context.newPage();
  await page.goto("/plants");                                 // the redirect is the app's own: the form is live by then
  await expect(page).toHaveURL(/\/login/);
  const newest = async () => {
    const res = await page.request.get(`${AUTH}/_test/magic-link?email=${encodeURIComponent(email)}`);
    return res.ok() ? (await res.json()).link as string : "";
  };
  const used = await newest();                                // this person may have signed in before: that link is spent
  let link = "";
  await expect(async () => {                                  // on a slow machine the first click can come before the form listens
    const send = page.getByRole("button", { name: "Email me a sign-in link" });
    if (await send.isVisible()) {
      await page.getByLabel("Work email").fill(email);
      await send.click();
    }
    await expect.poll(async () => {                           // there once the request the click made has been answered
      link = await newest();
      return link !== "" && link !== used;
    }, { timeout: 8_000 }).toBe(true);
  }).toPass({ timeout: 45_000 });
  await page.goto(link);
  await expect(page).not.toHaveURL(/\/(login|auth)(\/|\?|$)/);
  return { context, page };
}

/** Open one page and wait until its questions have been answered and no new one has gone out for a moment. */
async function open(page: Page, url: string, busy: { pending: Set<unknown>; last: number }) {
  busy.last = Date.now();
  await page.goto(url, { waitUntil: "load" }).catch(() => {});   // a page may send its visitor elsewhere
  const start = Date.now();
  await expect.poll(() => {
    const quiet = Date.now() - busy.last;
    return (quiet > 500 && busy.pending.size === 0) || quiet > 3_000 || Date.now() - start > 12_000;
  }, { intervals: [100], timeout: 20_000 }).toBe(true);
}

test.skip(!process.env.STACK_WALK, "set STACK_WALK=1 (CI: the role-walk job)");

test("every page, as every role, is refused nothing that is not listed", async ({ browser }) => {
  test.setTimeout(30 * 60_000);
  const { paths, skipped } = await addresses();
  const only = process.env.WALK_ROLES?.split(",");
  const pages = process.env.WALK_PAGES ? paths.filter((p) => new RegExp(process.env.WALK_PAGES!).test(p)) : paths;
  const queue = ROLES.filter(([role]) => !only || only.includes(role));
  const refused: Refusal[] = [];

  const walk = async () => {
    for (let next = queue.shift(); next; next = queue.shift()) {
      const [role, email] = next;
      const { context, page } = await signIn(browser, email());
      const busy = { pending: new Set<unknown>(), last: Date.now() };
      let at = "/";
      page.on("request", (r) => { if (r.url().startsWith(API)) { busy.pending.add(r); busy.last = Date.now(); } });
      page.on("requestfailed", (r) => busy.pending.delete(r));
      page.on("response", (r) => {
        const req = r.request();
        if (!r.url().startsWith(API)) return;
        busy.pending.delete(req);
        busy.last = Date.now();
        if ([401, 403, 404].includes(r.status()))
          refused.push({ role, page: template(at), status: r.status(), method: req.method(), path: r.url().slice(API.length) });
      });
      for (const p of pages) { at = p; await open(page, p, busy); }
      await context.close();
    }
  };
  await Promise.all(Array.from({ length: AT_ONCE }, walk));

  const out = path.resolve(__dirname, "../../../stack/out/role-walk.json");
  writeFileSync(out, JSON.stringify({ pages: pages.length, skipped, refused }, null, 1));
  const unlisted = refused.filter((r) => !ALLOWED_REFUSALS.some((a) =>
    a.status === r.status && a.method === r.method && a.path.test(template(r.path)) && (!a.roles || a.roles.includes(r.role))));
  expect([...new Set(unlisted.map((r) => `${r.role} ${r.page}: ${r.status} ${r.method} ${template(r.path)}`))]).toEqual([]);
});

test("a role changed while someone works: the parts follow at the next page, without a reload", async ({ browser }) => {
  const owner = await api("owner");
  const id = who("maintenance").user_id;
  const org = (await owner.get("/org")).body;
  const seat = org.positions.find((p: { user_id: string }) => p.user_id === id);
  const move = async (department: string) => expect((await owner.call("PATCH", `/org/positions/${seat.id}`, { department })).status).toBe(204);

  const { context, page } = await signIn(browser, who("maintenance").email);
  const refused: string[] = [];
  page.on("response", (r) => { if (r.url().startsWith(API) && [401, 403].includes(r.status())) refused.push(`${r.status()} ${r.url().slice(API.length)}`); });
  const go = (to: string) => page.evaluate((p) => (window as unknown as { next: { router: { push(p: string): void } } }).next.router.push(p), to);
  const closed = page.locator("[data-not-for-you]:visible");
  try {
    await page.goto("/departments");
    await expect(closed).toBeVisible();
    await page.evaluate(() => { (window as unknown as { samePage: boolean }).samePage = true; });

    await move("plant_leadership");
    await go("/tickets");
    await expect(page).toHaveURL(/\/tickets$/);
    await go("/departments");
    await expect(page.getByRole("heading", { name: "Departments", level: 1 })).toBeVisible();
    await expect(closed).toHaveCount(0);

    await move("maintenance");
    await go("/tickets");
    await expect(page).toHaveURL(/\/tickets$/);
    await go("/departments");
    await expect(closed).toBeVisible();
    expect(await page.evaluate(() => (window as unknown as { samePage?: boolean }).samePage)).toBe(true);
    expect(refused).toEqual([]);
  } finally {
    await move("maintenance");
    await context.close();
  }
});

/**
 * Brief 392: what a menu offers, opens. For each role: every entry of the sidebar (all sections and All pages) and
 * every settings tab is opened, and none may answer "not for you" or "no access". Nobody here is Racklore staff, so
 * no menu may offer an Admin page.
 */
test("every sidebar entry and settings tab a role sees opens for that role", async ({ browser }) => {
  test.setTimeout(30 * 60_000);
  const problems: string[] = [];
  for (const [role, email] of ROLES) {
    const { context, page } = await signIn(browser, email());
    const busy = { pending: new Set<unknown>(), last: Date.now() };
    page.on("request", (r) => { if (r.url().startsWith(API)) { busy.pending.add(r); busy.last = Date.now(); } });
    page.on("requestfailed", (r) => busy.pending.delete(r));
    page.on("response", (r) => { if (r.url().startsWith(API)) { busy.pending.delete(r.request()); busy.last = Date.now(); } });
    const hrefs = async (links: string) =>
      [...new Set(await page.locator(links).evaluateAll((all) => all.map((a) => a.getAttribute("href") ?? "")))].filter((h) => h.startsWith("/"));

    await open(page, "/", busy);
    // The outside partner belongs to no company: the app sends them to set one up, and there is no menu to follow.
    if (role === "partner" && /\/onboard/.test(page.url())) { await context.close(); continue; }
    const menu = page.locator("aside[data-shell-chrome]");
    await expect(menu.locator('[data-nav-ready="true"]')).toBeAttached();
    const shut = menu.locator('[data-nav-all][data-open="false"] > button, [data-nav-section][data-open="false"] > button');
    for (let i = 0; i < 20 && (await shut.count()) > 0; i++) await shut.first().click();
    const offered = await hrefs("aside[data-shell-chrome] nav a[href]");
    expect(offered.length, `${role}: the sidebar is there`).toBeGreaterThan(3);

    await open(page, "/settings/team", busy);
    if (await page.locator("[data-settings-group]").first().isVisible()) offered.push(...await hrefs('nav[aria-label="Settings"] a[href]'));

    for (const href of new Set(offered)) {
      if (href.startsWith("/admin")) { problems.push(`${role}: offered ${href}`); continue; }
      await open(page, href, busy);
      if (await page.locator("[data-not-for-you]:visible, [data-no-access]:visible").count()) problems.push(`${role}: ${href} does not open`);
    }
    await context.close();
  }
  expect(problems).toEqual([]);
});
