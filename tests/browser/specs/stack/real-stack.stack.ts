import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 166: the pilot path on the real stack. The web app talks to the real API (Postgres with RLS, inline jobs),
 * the demo tenant is seeded by scripts/seed_demo.py, and sign-in goes through the magic-link flow of @supabase/ssr
 * (tests/stack/fake_auth.py stands in for Supabase Auth; the API checks the JWT for real).
 *
 * One serial story: sign in as the seeded owner -> upload a small stop log for Line 2 -> see its stops on the line's
 * KPIs page -> open an incident on the Filler and add a note -> run the KPI check page. Synthetic data only.
 */
const AUTH = process.env.STACK_AUTH_URL ?? "http://127.0.0.1:9166";
const EMAIL = process.env.STACK_EMAIL ?? "demo.owner@lakeside-bottling.example";
const RUN = Date.now().toString(36);
const visible = { visible: true } as const;

test.describe.configure({ mode: "serial" });

let page: Page;
let lineId = "";

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage();
});
test.afterAll(async () => {
  await page.close();
});

/** yyyy-mm-dd hh:mm in local time, `daysAgo` days back at `hh:mm`. */
function at(daysAgo: number, hh: number, mm: number): string {
  const d = new Date();
  d.setDate(d.getDate() - daysAgo);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(hh)}:${p(mm)}`;
}

function stopLog(): string {
  return [
    "Machine,Start,End,Reason",
    `Filler,${at(1, 6, 10)},${at(1, 6, 52)},Bowl low level stack-${RUN}`,
    `Capper,${at(1, 9, 5)},${at(1, 9, 20)},Cap chute jam`,
    `Filler,${at(2, 14, 0)},${at(2, 14, 25)},Bowl low level stack-${RUN}`,
  ].join("\n") + "\n";
}

test("sign in as the seeded demo owner", async () => {
  await page.goto("/plants");
  await expect(page).toHaveURL(/\/login/);
  await page.getByLabel("Work email").fill(EMAIL);
  await page.getByRole("button", { name: "Email me a sign-in link" }).click();
  await expect(page.getByText(`Check ${EMAIL} for a sign-in link`)).toBeVisible();

  // The "email": the stand-in's test mailbox hands back the magic link.
  const res = await page.request.get(`${AUTH}/_test/magic-link?email=${encodeURIComponent(EMAIL)}`);
  expect(res.ok()).toBeTruthy();
  const { link } = await res.json();
  await page.goto(link);   // -> /auth/callback?code=… -> session cookie -> /plants
  await expect(page).toHaveURL(/\/plants$/);
  await expect(page.getByRole("heading", { level: 1, name: "Plants" })).toBeVisible();

  // The plants list in the page, not the plant switcher in the context bar (brief 231), which opens the plant hub.
  await page.getByRole("main").getByRole("link", { name: "Lakeside Bottling" }).first().click();
  await expect(page).toHaveURL(/\/plants\/[0-9a-f-]{36}$/);
  await page.getByRole("link", { name: /Line 2/ }).filter(visible).first().click();
  await expect(page).toHaveURL(/\/lines\/[0-9a-f-]{36}$/);
  lineId = page.url().split("/lines/")[1];
  await expect(page.getByText("Sample data", { exact: true })).toHaveCount(0);   // real API, not the browser's mock data
});

test("upload a small stop log and see it on the line", async () => {
  await page.goto(`/add-data/table?line=${lineId}`);
  await expect(page.getByRole("heading", { name: "Bring any table" })).toBeVisible();
  await page.waitForLoadState("networkidle");   // hydrated: a file set before React binds the input is lost
  const readTable = page.getByRole("button", { name: "Read table" });
  await expect(async () => {
    await page.locator("input[type=file]").setInputFiles({ name: `stops-${RUN}.csv`, mimeType: "text/csv", buffer: Buffer.from(stopLog()) });
    await expect(readTable).toBeEnabled({ timeout: 2_000 });
  }).toPass({ timeout: 15_000 });
  await page.getByLabel("Source name").fill(`Stack stop log ${RUN}`);
  await readTable.click();

  await expect(page.getByText("2. Check each column")).toBeVisible();
  await page.getByLabel(/I checked each column and the preview/).check();
  await page.getByRole("button", { name: /^Import 3 rows$/ }).click();
  await expect(page.getByRole("heading", { name: "Imported" })).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: "3 rows imported" })).toBeVisible();

  await page.goto(`/lines/${lineId}/kpis`);
  await expect(page.getByRole("heading", { name: "Where does Line 2 lose time?" })).toBeVisible();
  await expect(page.getByText(`Most time is lost to Bowl low level stack-${RUN} on Filler`).filter(visible)).toBeVisible();
  await expect(page.getByText("No MES data for this line yet")).toHaveCount(0);
});

test("open an incident and add a note", async () => {
  const title = `Filler bowl low again (${RUN})`;
  const note = `Topped up the bowl, checked the level probe (${RUN})`;
  await page.goto("/incidents/new");
  await page.waitForLoadState("networkidle");
  await page.getByLabel("What is wrong").fill(title);
  await page.getByRole("combobox", { name: "Machine" }).selectOption({ label: "Filler · Line 2" });
  await page.getByRole("button", { name: "Open incident" }).click();
  await expect(page).toHaveURL(/\/incidents\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();

  await page.getByRole("button", { name: "Note", exact: true }).click();
  await page.locator("#quick-text").fill(note);   // the quick log's "What" box (another form on the page has a "What" too)
  // wait for the save itself: the note's text is also in the box it was typed in, so seeing it proves nothing yet
  const saved = page.waitForResponse((r) => r.request().method() === "POST" && /\/incidents\/[0-9a-f-]{36}\//.test(r.url()));
  await page.getByRole("button", { name: "Log note" }).click();
  expect((await saved).ok()).toBe(true);
  await expect(page.getByText(note).filter(visible).first()).toBeVisible();

  await page.reload();   // stored, not just shown
  await expect(page.getByText(note).filter(visible).first()).toBeVisible();
});

test("run the KPI check page", async () => {
  await page.goto(`/lines/${lineId}/kpi-check`);
  await expect(page.getByRole("heading", { level: 1, name: "Does Racklore's OEE match the plant's own number?" })).toBeVisible();
  await expect(page.locator('[data-kpi-tile="oee"]').filter(visible)).toBeVisible();
  // The seeded line has stops but no per-shift production counts yet: the check says so instead of guessing.
  await expect(page.getByText("No production counts for this line in this range yet.").filter(visible).first()).toBeVisible();
  await expect(page.getByText("Sample data", { exact: true })).toHaveCount(0);
});
