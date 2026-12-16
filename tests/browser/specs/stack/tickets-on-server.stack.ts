import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 203: tickets are saved on the server. Signed in on the real stack (real API, Postgres with RLS), a ticket, its
 * comment and its file are still there after a reload, and nothing about them is kept in the browser's storage. Who sees
 * what between two people is proved at the API level (tests/e2e/test_tickets_on_server.py); this spec proves the screens
 * read and write through that API. One serial story. Synthetic data only; the sample tickets are labelled sample.
 */
const AUTH = process.env.STACK_AUTH_URL ?? "http://127.0.0.1:9166";
const EMAIL = process.env.STACK_EMAIL ?? "demo.owner@lakeside-bottling.example";
const RUN = Date.now().toString(36);

test.describe.configure({ mode: "serial" });

let page: Page;
test.beforeAll(async ({ browser }) => { page = await browser.newPage(); });
test.afterAll(async () => { await page.close(); });

test("sign in and open the tickets list", async () => {
  await page.goto("/plants");
  await expect(page).toHaveURL(/\/login/);
  await page.getByLabel("Work email").fill(EMAIL);
  await page.getByRole("button", { name: "Email me a sign-in link" }).click();
  const res = await page.request.get(`${AUTH}/_test/magic-link?email=${encodeURIComponent(EMAIL)}`);
  expect(res.ok()).toBeTruthy();
  const { link } = await res.json();
  await page.goto(link);
  await expect(page).toHaveURL(/\/plants$/);
  await page.goto("/tickets");
  await expect(page.getByText("Sample data", { exact: true })).toHaveCount(0);   // the server's tickets, not the browser's demo
});

test("a new plant starts empty; load sample tickets (labelled sample)", async () => {
  const load = page.getByRole("button", { name: "Load sample tickets" });
  const rows = page.getByTestId("ticket-row");
  await page.waitForLoadState("networkidle");
  await expect(load.or(rows.first())).toBeVisible();   // wait for the list to answer: empty (the button) or with tickets
  if (await load.isVisible()) await load.click();
  await expect(rows.first()).toBeVisible();
  await expect(page.getByText("Sample:").first()).toBeVisible();
});

// The write that carries this run's words; marking the ticket read is a write to /tickets too and must not count.
const saved = (page: Page) => page.waitForResponse((r) => r.request().method() !== "GET" && /\/tickets/.test(r.url()) && (r.request().postData() ?? "").includes(RUN) && r.ok());

test("a comment and a file are saved on the server: they survive a reload", async () => {
  await page.getByTestId("ticket-row").first().getByRole("link").first().click();
  await expect(page).toHaveURL(/\/tickets\/[0-9a-f-]{36}$/);
  const url = page.url();
  await page.waitForLoadState("networkidle");

  const note = `Checked the drive belt ${RUN}`;
  await page.getByRole("textbox", { name: "Comment" }).fill(note);
  await Promise.all([saved(page), page.getByRole("button", { name: "Comment", exact: true }).click()]);   // the server has it
  await expect(page.getByText(note)).toBeVisible();
  await page.reload();
  await expect(page.getByText(note)).toBeVisible();

  const name = `oil-${RUN}.txt`;
  await page.getByLabel("Attach files").setInputFiles({ name, mimeType: "text/plain", buffer: Buffer.from("oil on the housing, synthetic") });
  await page.getByRole("textbox", { name: "Comment" }).fill(`Photo of the leak ${RUN}`);
  await Promise.all([saved(page), page.getByRole("button", { name: "Comment", exact: true }).click()]);
  await expect(page.getByRole("button", { name, exact: true }).first()).toBeVisible();
  await page.goto(url);
  await expect(page.getByRole("button", { name, exact: true }).first()).toBeVisible();   // read back from the server's file store
});

test("nothing about tickets is kept in this browser", async () => {
  const keys = await page.evaluate(() => [...Object.keys(localStorage), ...Object.keys(sessionStorage)].filter((k) => /tickets|racklore\.teams|racklore\.access|racklore\.projects/.test(k)));
  expect(keys).toEqual([]);
});
