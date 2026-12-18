import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 266: the two most important department journeys on the real stack (real API, Postgres with RLS, inline jobs).
 *  1. Maintenance: a work order for a fault is closed as fixed with the fix written down; the next work order for the
 *     same fault on the same machine shows that fix as "last time".
 *  2. Process engineering: an engineering change request cannot be approved by the person who asked for it; the API
 *     decides that, not the screen.
 * The mock-mode versions of all eight department journeys are tests/browser/specs/journeys/*.journey.spec.ts.
 * Synthetic data only. One serial story per journey, found by role and label. The file name starts with z- on purpose:
 * these specs create tickets, and tickets-on-server.stack.ts expects to start from a plant with none.
 */
const AUTH = process.env.STACK_AUTH_URL ?? "http://127.0.0.1:9166";
const EMAIL = process.env.STACK_EMAIL ?? "demo.owner@lakeside-bottling.example";
const RUN = Date.now().toString(36);

test.describe.configure({ mode: "serial" });

let page: Page;
test.beforeAll(async ({ browser }) => {
  page = await browser.newPage();
  await page.goto("/plants");
  await expect(page).toHaveURL(/\/login/);
  await page.getByLabel("Work email").fill(EMAIL);
  await page.getByRole("button", { name: "Email me a sign-in link" }).click();
  const res = await page.request.get(`${AUTH}/_test/magic-link?email=${encodeURIComponent(EMAIL)}`);
  expect(res.ok()).toBeTruthy();
  await page.goto((await res.json()).link);
  await expect(page).toHaveURL(/\/plants$/);
});
test.afterAll(async () => { await page.close(); });

test.describe("maintenance: a fix written down is shown the next time the fault comes back", () => {
  const fault = `E-${RUN.toUpperCase().slice(-4)}`;
  let machine = "";
  const newOrder = async () => {
    await page.goto(`/tickets/new?kind=work_order&machine=${machine}&from=fault&fault=${fault}`);
    await page.getByRole("button", { name: "Create ticket" }).click();
    await expect(page).toHaveURL(/\/tickets\/[0-9a-f-]{36}$/);
    await expect(page.getByRole("heading", { level: 1 })).toContainText(fault);
  };

  test("pick a machine and open a work order for the fault", async () => {
    await page.goto("/tickets/new");
    const select = page.getByRole("combobox", { name: "Machine", exact: true }).first();
    await expect(select.locator("option").nth(1)).toBeAttached();
    machine = (await select.locator("option").nth(1).getAttribute("value")) ?? "";
    expect(machine).not.toBe("");
    await newOrder();
  });

  test("close it as fixed and write down the fix", async () => {
    await page.getByLabel("Close as").selectOption({ label: "Fixed" });
    const card = page.getByTestId("close-with-fix").filter({ visible: true });
    await expect(card).toBeVisible();
    await card.getByLabel(/^What fixed it/).fill(`Reseated the drive module ${RUN}`);
    await card.getByLabel(/^Minutes to fix/).fill("20");
    const name = card.getByLabel(/name/i);
    if (await name.count()) await name.first().fill("Demo Owner");
    await card.getByRole("button", { name: "Save the fix" }).click();
    await expect(card).toContainText(`Reseated the drive module ${RUN}`);
  });

  test("the next work order for the same fault shows it as last time", async () => {
    await newOrder();
    const fixes = page.getByTestId("last-time-panel").filter({ visible: true }).getByTestId("last-time-fix");
    await expect(fixes.first()).toContainText(`Reseated the drive module ${RUN}`);
    await expect(fixes.first()).toContainText(`same fault code ${fault}`);
  });
});

test.describe("process engineering: the requester cannot approve their own change", () => {
  const change = `Widen the reject chute ${RUN}`;
  const rows = () => page.getByTestId("department-row").filter({ visible: true });

  test("send an engineering change request", async () => {
    await page.goto("/departments/process_engineering/work");
    await expect(page.getByRole("heading", { level: 1, name: "Process engineering" })).toBeVisible();
    await page.getByRole("button", { name: "New: Engineering change request" }).click();
    await page.getByLabel("What changes").fill(change);
    await page.getByLabel("Why", { exact: true }).fill("Rejects jam");
    await page.getByLabel("Affected machines and SOPs").fill("Checkweigher");
    await page.getByRole("button", { name: "Send request" }).click();
    await expect(rows().filter({ hasText: change })).toBeVisible();
  });

  test("approving it as the requester is refused and it stays pending", async () => {
    const mine = rows().filter({ hasText: change });
    await mine.getByRole("button", { name: "Approve for Quality" }).click();
    await expect(page.getByRole("alert").filter({ hasText: "another person decides it" })).toBeVisible();
    await expect(mine.getByText("Approval: pending")).toBeVisible();
    await page.reload();
    await expect(rows().filter({ hasText: change }).getByText("Approval: pending")).toBeVisible();
  });
});
