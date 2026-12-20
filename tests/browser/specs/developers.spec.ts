import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 296: Settings > Developers. Mock project (offline web build, labelled sample data): subscribe to events and see
 * the signing secret once, pause and delete a subscription, replay a failed delivery, read the v1 reference and copy an example.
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

test.describe("developers @ 1440", () => {
  test("the page is in the settings menu and explains the three steps", async ({ page }) => {
    await seeded(page);
    await page.goto("/settings/api-keys");
    await page.getByRole("navigation", { name: "Settings" }).getByRole("link", { name: /Developers/ }).click();
    await expect(page).toHaveURL(/\/settings\/developers$/);
    await expect(page.getByRole("heading", { name: "Build on Racklore" })).toBeVisible();
    await expect(page.getByRole("link", { name: "API keys" }).last()).toBeVisible();
  });

  test("subscribe shows the secret once; pause and delete work", async ({ page }) => {
    await seeded(page);
    await page.goto("/settings/developers");
    const table = page.getByTestId("dt-webhooks");
    await expect(table.getByTestId("webhook-row")).toHaveCount(1);
    await page.getByRole("button", { name: "Subscribe to events" }).first().click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Address").fill("not a url");
    await expect(dialog.getByRole("button", { name: "Create subscription" })).toBeDisabled();
    await dialog.getByLabel("Address").fill("https://bi.example.com/hook");
    await dialog.getByLabel("Note").fill("Shift reports");
    await dialog.getByRole("checkbox", { name: /oee\.shift_closed/ }).check();
    await dialog.getByRole("button", { name: "Create subscription" }).click();
    await expect(dialog.getByRole("heading", { name: "Subscription created" })).toBeVisible();
    await expect(dialog.locator("input").first()).toHaveValue(/^whsec_/);
    await expect(dialog).toContainText("shown only once");
    await dialog.getByRole("button", { name: "I saved the secret" }).click();
    await expect(table.getByTestId("webhook-row")).toHaveCount(2);
    await expect(table).not.toContainText("whsec_");

    const row = table.getByTestId("webhook-row").filter({ hasText: "Shift reports" });
    await row.getByRole("button", { name: "Pause" }).click();
    await expect(row).toContainText("Paused");
    await row.getByRole("button", { name: "Delete" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Delete subscription" }).click();
    await expect(table.getByTestId("webhook-row")).toHaveCount(1);
  });

  test("a failed delivery is first in the log and can be replayed", async ({ page }) => {
    await seeded(page);
    await page.goto("/settings/developers");
    const log = page.getByTestId("dt-webhook-deliveries");
    const first = log.getByTestId("delivery-row").first();
    await expect(first).toContainText("Failed after 6 tries");
    await first.getByRole("button", { name: "Replay" }).click();
    await expect(log.getByTestId("delivery-row").filter({ hasText: "Failed after" })).toHaveCount(0);
  });

  test("the reference is rendered from the contract and the examples can be copied", async ({ page }) => {
    await seeded(page);
    await page.goto("/settings/developers");
    await expect(page.getByText("/v1/stops", { exact: true }).first()).toBeVisible();
    await page.getByText("List stops (downtime events), oldest first").first().click();
    await expect(page.getByText("from", { exact: false }).first()).toBeVisible();
    await expect(page.getByText("Check a webhook's signature (Python)")).toBeVisible();
    await expect(page.locator("pre code").first()).toContainText("/v1/stops");
  });
});
