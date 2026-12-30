import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 200: every ticket reaches the right team and person. Mock project (offline web build, localStorage demo).
 * Covers the team queue, take and hand back with a reason, a machine's QR page, the shift board, guest link expiry,
 * and My work at 390px. The demo user is on Maintenance and Controls.
 */

const TENANT_KEY = "cl.active-tenant.v1";
const PERSONA_KEY = "cl.persona.v1";
const ACME = "0193a000-0000-7000-8000-00000000acme";

async function seeded(page: Page, extra: Record<string, string> = {}, persona = "manager") {
  await page.addInitScript(([tk, pk, tenant, more, who]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona: who, home_line_id: "line-a1" }));
    window.localStorage.setItem(tk, tenant);
    for (const [k, v] of Object.entries(more)) window.localStorage.setItem(k, v);
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [TENANT_KEY, PERSONA_KEY, ACME, extra, persona] as const);
}

test.describe("team queue @ 1440", () => {
  test("a team queue lists its items with the routing reason, and the teams page lists every default team", async ({ page }) => {
    await seeded(page);
    await page.goto("/tickets/teams");
    const teams = page.getByRole("list", { name: "Teams" });
    for (const name of ["Maintenance", "Controls", "Quality", "Rework", "Production", "Engineering"]) await expect(teams).toContainText(name);
    await page.goto("/tickets/teams/t-controls");
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Controls");
    const items = page.getByTestId("queue-item");
    await expect(items.first()).toBeVisible();
    await expect(page.getByTestId("routing-reason").first()).toContainText("Controls");
  });

  test("take an item, then hand it back: a reason is required and it returns to the queue", async ({ page }) => {
    await seeded(page);
    await page.goto("/tickets/teams/t-maintenance");   // #1003 and #1005 wait for a taker; the demo user is on Maintenance
    const item = page.getByTestId("queue-item").filter({ hasText: "#1003" });
    await item.getByRole("button", { name: "Take", exact: true }).click();
    // Mine now: hand it back needs a reason.
    await item.getByRole("button", { name: "Hand back", exact: true }).click();
    await item.getByRole("button", { name: "Hand back", exact: true }).last().click();
    await expect(item.getByText("Say why you are handing it back.")).toBeVisible();
    await item.getByLabel("Reason for handing back").fill("On the other line until noon");
    await item.getByRole("button", { name: "Hand back", exact: true }).last().click();
    await expect(item.getByLabel("Reason for handing back")).toHaveCount(0);
    await expect(item.getByRole("button", { name: "Hand back", exact: true })).toHaveCount(0);   // no longer mine
  });
});

test.describe("outside the desk", () => {
  test("a machine's QR page shows its code and its open items", async ({ page }) => {
    await seeded(page);
    await page.goto("/tickets/scan/mach-filler");
    await expect(page.getByTestId("scan-view")).toBeVisible();
    await expect(page.getByTestId("machine-qr").locator("svg")).toBeVisible();
    await expect(page.getByRole("region", { name: "Print the code" })).toContainText("/tickets/scan/mach-filler");
  });

  test("the shift board needs a live token: unknown, revoked and expired links show a plain message", async ({ page }) => {
    const now = Date.now();
    const links = [
      { token: "rlk_live", kind: "board", ticket_id: null, label: "Shift board", created_at: new Date(now).toISOString(), created_by: "me", expires_at: null, revoked_at: null },
      { token: "rlk_gone", kind: "board", ticket_id: null, label: "Shift board", created_at: new Date(now).toISOString(), created_by: "me", expires_at: null, revoked_at: new Date(now).toISOString() },
    ];
    await seeded(page, { "racklore.access.v1": JSON.stringify(links) });
    await page.goto("/tickets/board/rlk_live");
    await expect(page.getByRole("main", { name: "Shift board" })).toBeVisible();
    await expect(page.getByRole("heading", { level: 1, name: "Shift board" })).toBeVisible();
    await expect(page.getByRole("button")).toHaveCount(0);                 // read-only: nothing to press
    await page.goto("/tickets/board/rlk_gone");
    await expect(page.getByText("This link was switched off by an admin.")).toBeVisible();
    await page.goto("/tickets/board/rlk_never");
    await expect(page.getByText("This link is not valid.")).toBeVisible();
  });

  test("a guest link opens one ticket to read and comment, and stops when it expires", async ({ page }) => {
    const now = Date.now();
    const links = [
      { token: "rlk_g_ok", kind: "guest", ticket_id: "seed-2", label: "OEM tech", created_at: new Date(now).toISOString(), created_by: "me", expires_at: new Date(now + 86_400_000).toISOString(), revoked_at: null },
      { token: "rlk_g_old", kind: "guest", ticket_id: "seed-2", label: "OEM tech", created_at: new Date(now - 5 * 86_400_000).toISOString(), created_by: "me", expires_at: new Date(now - 86_400_000).toISOString(), revoked_at: null },
    ];
    await seeded(page, { "racklore.access.v1": JSON.stringify(links) });
    await page.goto("/tickets/guest/rlk_g_ok");
    const main = page.getByRole("main", { name: "Guest ticket" });
    await expect(main).toBeVisible();
    await expect(main).toContainText("Filler ethernet bridge drops link on night shift");
    await main.getByLabel("Add a comment").fill("Check the bridge firmware");
    await main.getByRole("button", { name: /comment|send|post/i }).click();
    await expect(main.getByRole("list", { name: "Comments" })).toContainText("Check the bridge firmware");
    await page.goto("/tickets/guest/rlk_g_old");
    await expect(page.getByText(/This link has expired/)).toBeVisible();
    await expect(page.getByRole("main", { name: "Guest ticket" })).toHaveCount(0);
  });
});

test.describe("My work on a phone @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });
  test("big buttons, no sideways scroll", async ({ page }) => {
    await seeded(page);
    await page.goto("/tickets/mine");
    const phone = page.getByTestId("my-phone");
    await expect(phone).toBeVisible();
    await expect(page.getByRole("heading", { level: 1, name: "My work" })).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(1);
    const buttons = phone.getByRole("button");
    const n = await buttons.count();
    for (let i = 0; i < Math.min(n, 4); i++) {
      const box = await buttons.nth(i).boundingBox();
      if (box) expect(box.height).toBeGreaterThanOrEqual(44);
    }
  });
});

test.describe("the two new roles", () => {
  const primary = (page: Page) => page.getByRole("navigation", { name: "Primary" });
  const pins = (page: Page) => primary(page).locator("[data-nav-pins] a");
  /** The department's pages are under All pages, whose links are only there once it is open. */
  const area = async (page: Page) => {
    await primary(page).getByRole("button", { name: /^All pages/ }).click();
    return primary(page).locator('[data-nav-section="area"] a');
  };

  test("the Role control offers five roles and Quality sees its department's pages", async ({ page }) => {
    await seeded(page, {}, "quality");
    await page.goto("/");
    const role = page.getByRole("combobox", { name: "Role" });
    await expect(role).toHaveValue("quality");
    await expect(role.locator("option")).toHaveText(["Line owner", "Plant manager", "Maintenance", "Quality", "Controls"]);
    await expect(pins(page)).toHaveText(["Home"]);                                    // brief 246: the department section holds its pages
    await expect(await area(page)).toHaveText(["My lines", "Tickets", "Incidents", "Operator rounds", "Line book", /^Weekly review/, "Reports"]);
  });

  test("Controls starts with the data pages, and a page outside the role still opens with a banner", async ({ page }) => {
    await seeded(page, {}, "controls");
    await page.goto("/");
    await expect(page.getByRole("combobox", { name: "Role" })).toHaveValue("controls");
    await expect(pins(page)).toHaveText(["Home"]);
    await expect(await area(page)).toHaveText(["Machines", "What changed", "HMI screens", "Connect data", "Data health", "Tickets", "Line book"]);
    // The company owner never gets the role banner (brief 330): open the page as a plain member.
    await page.addInitScript(() => window.localStorage.setItem("cl.active-tenant.v1", "0193a000-0000-7000-8000-0000lakeside"));
    await page.goto("/spares");
    await expect(page.locator("[data-role-banner]")).toBeVisible();
    await expect(page.getByRole("main")).toBeVisible();
  });
});
