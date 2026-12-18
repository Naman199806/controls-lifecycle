import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 204: notifications that reach people. Mock project (offline web build, in-browser demo: it never sends).
 * Covers the plant admin's channel page (save, send a test, turn on, off, SMS), the delivery log with retried and
 * failed rows, the plant safety setting, a person's own modes and mobile number, and the signed unsubscribe page.
 */

const TENANT_KEY = "cl.active-tenant.v1";
const PERSONA_KEY = "cl.persona.v1";
const ACME = "0193a000-0000-7000-8000-00000000acme";

async function seeded(page: Page, persona = "manager") {
  await page.addInitScript(([tk, pk, tenant, who]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona: who, home_line_id: "line-a1" }));
    window.localStorage.setItem(tk, tenant);
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [TENANT_KEY, PERSONA_KEY, ACME, persona] as const);
}

test.describe("plant admin channels @ 1440", () => {
  test("a channel is saved off, tested, then turned on; the page offers only the next step", async ({ page }) => {
    await seeded(page);
    await page.goto("/settings/notifications");
    const slack = page.getByTestId("channel-slack");
    await expect(slack).toContainText("Not set up");
    await expect(slack.getByRole("button", { name: "Send a test message" })).toHaveCount(0);   // nothing to test yet
    await slack.getByLabel("Incoming webhook URL").fill("https://hooks.slack.com/services/T0/B0/verysecret99");
    await slack.getByRole("button", { name: /^Save/ }).click();
    await expect(slack).toContainText("Send a test");                                          // saved, off, untested
    await expect(slack.getByRole("button", { name: "Turn on" })).toHaveCount(0);
    await slack.getByRole("button", { name: "Send a test message" }).click();
    await expect(slack).toContainText("Tested, turned off", { timeout: 15_000 });
    await slack.getByRole("button", { name: "Turn on" }).click();
    await expect(slack.getByText("On", { exact: true })).toBeVisible();
    await slack.getByRole("button", { name: "Turn off" }).click();
    await expect(slack).toContainText("Tested, turned off");
    await expect(page.locator("body")).not.toContainText("verysecret");                       // the URL is never shown back in full
  });

  test("SMS has no secret field: only the name of the variable the worker reads", async ({ page }) => {
    await seeded(page);
    await page.goto("/settings/notifications");
    const sms = page.getByTestId("channel-sms");
    await expect(sms).toContainText("Text messages");
    await expect(sms.getByLabel("Token variable")).toBeVisible();
    await expect(sms.getByLabel(/password|secret|auth token$/i)).toHaveCount(0);
    await sms.getByLabel("Provider account id").fill("AC12345678");
    await sms.getByLabel("Sending number").fill("5550001111");
    await expect(sms.getByText(/\+15551234567/)).toBeVisible();                               // bad number caught while typing
    await expect(sms.getByRole("button", { name: /^Save/ })).toBeDisabled();
    await sms.getByLabel("Sending number").fill("+15550001111");
    await sms.getByLabel("Token variable").fill("SMS_AUTH_TOKEN");
    await sms.getByRole("button", { name: /^Save/ }).click();
    await expect(sms).toContainText("Send a test");
  });

  test("urgent safety items ignoring quiet hours is a plant setting, off by default", async ({ page }) => {
    await seeded(page);
    await page.goto("/settings/notifications");
    const box = page.getByRole("checkbox", { name: /Urgent safety items ignore quiet hours/ });
    await expect(box).not.toBeChecked();
    await box.check();
    await page.reload();
    await expect(box).toBeChecked();
  });

  test("the delivery log shows the last messages with failed rows and a retry", async ({ page }) => {
    await seeded(page);
    await page.goto("/settings/notifications");
    const log = page.getByRole("heading", { name: "Delivery log" });
    await expect(log).toBeVisible();
    await expect(page.getByText("teams: HTTP 502")).toBeVisible();
    await page.getByRole("button", { name: "Retry" }).first().click();
    await expect(page.getByText("Retrying").first()).toBeVisible();
  });
});

test.describe("my notifications", () => {
  test("I choose a mode per channel and add my own mobile number; text needs the number", async ({ page }) => {
    await seeded(page, "maintenance");
    await page.goto("/settings/notifications");
    const panel = page.getByTestId("my-modes");
    await expect(panel.getByLabel("Email mode")).toHaveValue("assigned");
    await expect(panel.getByLabel("Text message mode")).toHaveValue("off");
    await panel.getByLabel("Text message mode").selectOption("assigned");
    await panel.getByLabel("My mobile number").focus();
    await panel.getByLabel("My mobile number").blur();                       // the error shows after leaving the field
    await expect(panel.getByText("Add your mobile number to get text messages.").first()).toBeVisible();
    await panel.getByLabel("My mobile number").fill("+15551234567");
    await panel.getByLabel("Email mode").selectOption("digest");
    await panel.getByRole("button", { name: "Save how I hear about it" }).click();
    await expect(panel.getByRole("status")).toContainText("Saved");
    await page.reload();
    await expect(page.getByTestId("my-modes").getByLabel("Email mode")).toHaveValue("digest");
    await expect(page.getByTestId("my-modes").getByLabel("In app mode")).toBeDisabled();       // the inbox is always on
  });

  test("my modes fit a phone at 390px", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await seeded(page, "maintenance");
    await page.goto("/settings/notifications");
    const panel = page.getByTestId("my-modes");
    await expect(panel).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(1);
  });
});

test.describe("unsubscribe link", () => {
  test("a link without a valid token says so, and needs no login", async ({ page }) => {
    await page.goto("/unsubscribe");
    await expect(page.getByTestId("unsubscribe")).toContainText("This link is not valid");
    await page.goto("/unsubscribe?token=not-a-real-token");
    await expect(page.getByTestId("unsubscribe")).toContainText(/not valid|Checking/);
  });
});
