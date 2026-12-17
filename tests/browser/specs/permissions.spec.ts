import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 206: who can do what. Mock project (offline web build, labelled sample data). Covers the permission matrix
 * (tighten only, safety rules locked), the audit trail's area filter, device/IP and before/after, CSV export, and the
 * one list of board and guest links with one-click revoke.
 */

const TENANT_KEY = "cl.active-tenant.v1";
const PERSONA_KEY = "cl.persona.v1";
const ACME = "0193a000-0000-7000-8000-00000000acme";

async function seeded(page: Page) {
  await page.addInitScript(([tk, pk, tenant]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona: "manager", home_line_id: "line-a1" }));
    window.localStorage.setItem(tk, tenant);
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [TENANT_KEY, PERSONA_KEY, ACME] as const);
}

test.describe("permission matrix @ 1440", () => {
  test("the matrix lists every area; an admin can take a permission away and save it", async ({ page }) => {
    await seeded(page);
    await page.goto("/settings/permissions");
    await expect(page.getByRole("heading", { name: "Permissions", exact: true })).toBeVisible();
    for (const area of ["Tickets", "Projects", "Line book", "Teams and routing", "Connections", "Plant settings"]) {
      await expect(page.getByRole("heading", { name: area, exact: true })).toBeVisible();
    }
    await expect(page.getByTestId("my-permissions")).toContainText("you can do everything");
    const closeRow = page.locator('tr[data-action="tickets.close"]');
    const box = closeRow.getByRole("checkbox", { name: /Maintenance: Allowed, close a ticket/ });
    await expect(box).toBeChecked();
    const save = page.getByRole("button", { name: "Save permissions" });
    await expect(save).toBeDisabled();
    await box.uncheck();
    await expect(save).toBeEnabled();
    await save.click();
    await expect(page.getByRole("status").filter({ hasText: "Saved" })).toBeVisible();
    await expect(closeRow.getByRole("checkbox", { name: /Maintenance: Removed by an admin/ })).not.toBeChecked();
  });

  test("tighten only: a role without the permission has no checkbox, and a safety rule is locked", async ({ page }) => {
    await seeded(page);
    await page.goto("/settings/permissions");
    const routing = page.locator('tr[data-action="routing.edit"]');
    await expect(routing.getByRole("checkbox", { name: /Maintenance/ })).toHaveCount(0);          // not a default: nobody can add it
    await expect(routing.getByRole("checkbox", { name: /Plant manager/ })).toBeVisible();
    const safety = page.locator('tr[data-action="line_book.approve.safety"]');
    await expect(safety.getByLabel(/Quality: Allowed \(safety rule\)/)).toContainText("locked");
    await expect(safety.getByRole("checkbox", { name: /Quality/ })).toHaveCount(0);               // cannot be removed
  });

  test("session timeout per plant is a choice, not free text", async ({ page }) => {
    await seeded(page);
    await page.goto("/settings/permissions");
    const select = page.getByLabel(/sign out after/i).first();
    await select.selectOption("30");
    await expect(page.getByRole("status").filter({ hasText: "30 minutes" })).toBeVisible();
  });
});

test.describe("audit trail @ 1440", () => {
  test("filter by area shows permission and link changes with device, IP and before/after; export explains itself offline", async ({ page }) => {
    await seeded(page);
    await page.goto("/settings/audit", { waitUntil: "networkidle" }); // pick the filter after hydration, or React resets it
    await page.getByRole("combobox", { name: /^Area/ }).selectOption({ label: "Permissions" });
    await expect(page.getByRole("combobox", { name: /^Area/ })).toHaveValue(/perm/i);
    await page.getByRole("button", { name: "Search", exact: true }).click();
    const row = page.getByRole("row").filter({ hasText: "Permissions changed" });
    await expect(row).toBeVisible();
    await expect(row).toContainText("Computer · 203.0.113.9");
    await expect(row).toContainText("before: denied 0");
    await expect(row).toContainText("after: denied 1");
    await expect(page.getByRole("row").filter({ hasText: "loto record" })).toHaveCount(0);        // the filter excluded other areas
    await page.getByRole("combobox", { name: /^Area/ }).selectOption({ label: "Board and guest links" });
    await page.getByRole("button", { name: "Search", exact: true }).click();
    await expect(page.getByRole("row").filter({ hasText: "Link revoked" })).toContainText("Phone · 198.51.100.4");
    await page.getByRole("button", { name: "Export CSV" }).click();
    await expect(page.getByText(/exports are built by the API/i)).toBeVisible();
  });
});

test.describe("links that need no login @ 1440", () => {
  test("one list with who made each link, when it expires and when it was last opened; revoke is one click plus a confirm", async ({ page }) => {
    await seeded(page);
    await page.goto("/settings/links");
    await expect(page.getByRole("heading", { name: "Links that need no login" })).toBeVisible();
    const guest = page.locator('tr[data-link="l-guest"]');
    await expect(guest).toContainText("Ticket 42: Servo fault on filler");
    await expect(guest).toContainText("Ravi Menon");
    await expect(guest).toContainText("in 5 days");
    await expect(guest).toContainText("1 day ago");
    await expect(page.locator('tr[data-link="l-guest2"]')).toContainText("never opened");
    await expect(page.locator('tr[data-link="l-board"]')).toContainText("in 21 days");
    await guest.getByRole("button", { name: /Revoke Ticket 42/ }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("stop working for everyone holding it");
    await dialog.getByRole("button", { name: "Revoke link" }).click();
    await expect(page.getByRole("status").filter({ hasText: "It stopped working straight away" })).toBeVisible();
    await expect(page.locator('tr[data-link="l-guest"]')).toHaveCount(0);
    await page.getByLabel("Show expired and revoked").check();
    await expect(page.locator('tr[data-link="l-guest"]')).toContainText("revoked");
  });
});

test.describe("permissions @ 390", () => {
  test("the matrix scrolls sideways instead of squashing, and links stay readable", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 800 });
    await seeded(page);
    await page.goto("/settings/permissions");
    await expect(page.getByRole("heading", { name: "Tickets", exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
    await page.goto("/settings/links");
    await expect(page.locator('tr[data-link="l-guest"]')).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
  });
});
