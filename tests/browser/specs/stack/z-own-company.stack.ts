import { expect, test, type Browser } from "@playwright/test";
import { who, OWNER } from "./people";

/**
 * Brief 392 on the real stack: a company's owner makes an API key for their own company and sees it once; their manager
 * is offered neither the tab nor an Admin entry, and nor is the owner an Admin entry. Sample company, synthetic people.
 */
const AUTH = process.env.STACK_AUTH_URL ?? "http://127.0.0.1:9166";
const WEB = process.env.STACK_WEB_URL ?? "http://localhost:3166";

async function signIn(browser: Browser, email: string) {
  const context = await browser.newContext({ baseURL: WEB });
  const page = await context.newPage();
  await page.goto("/plants");
  await expect(page).toHaveURL(/\/login/);
  await page.getByLabel("Work email").fill(email);
  await page.getByRole("button", { name: "Email me a sign-in link" }).click();
  let link = "";
  await expect.poll(async () => {
    const res = await page.request.get(`${AUTH}/_test/magic-link?email=${encodeURIComponent(email)}`);
    link = res.ok() ? (await res.json()).link : "";
    return link;
  }).not.toBe("");
  await page.goto(link);
  await expect(page).not.toHaveURL(/\/(login|auth)(\/|\?|$)/);
  return { context, page };
}

test("the owner makes a key for their company; the Admin pages stay Racklore's", async ({ browser }) => {
  const { context, page } = await signIn(browser, OWNER);
  const tabs = page.getByRole("navigation", { name: "Settings" });
  await page.goto("/settings/api-keys");
  await expect(tabs.getByRole("link", { name: /API keys/ })).toBeVisible();
  await page.getByRole("button", { name: "Create API key" }).first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name", { exact: false }).first().fill("Sample reader key");
  await dialog.getByRole("button", { name: "Create key" }).click();
  await expect(dialog.getByRole("textbox", { name: "New API key" })).toBeVisible();
  await dialog.getByRole("button", { name: "I saved the key" }).click();
  await expect(page.getByText("Sample reader key").first()).toBeVisible();

  await expect(page.locator('aside[data-shell-chrome] a[href^="/admin"]')).toHaveCount(0);
  await page.goto("/admin/pipeline");
  await expect(page.locator('[data-not-for-you="staff"]')).toBeVisible();
  await context.close();
});

test("a manager is offered no settings tab the server refuses", async ({ browser }) => {
  const { context, page } = await signIn(browser, who("plant_leadership").email);
  const tabs = page.getByRole("navigation", { name: "Settings" });
  await page.goto("/settings/team");
  await expect(tabs.getByRole("link", { name: /Team/ }).first()).toBeVisible();
  for (const href of ["/settings/ai-usage", "/settings/api-keys", "/settings/developers", "/settings/integrations",
    "/settings/integrations/connections", "/settings/integrations/partners"]) {
    await expect(tabs.locator(`a[href="${href}"]`)).toHaveCount(0);
  }
  await context.close();
});

test("quality sends an improvement idea and is offered no list it may not read", async ({ browser }) => {
  const { context, page } = await signIn(browser, who("quality").email);
  await page.goto("/departments/quality/work/idea");
  const form = page.locator("div.max-w-md > button:visible");
  await form.first().click();                                     // what it helps
  await form.first().click();                                     // where
  await page.getByRole("button", { name: "Send idea" }).click();
  await expect(page.getByText("Idea sent. It has your name on it.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Another idea" })).toBeVisible();
  await expect(page.getByRole("link", { name: "See the ideas" })).toHaveCount(0);
  await context.close();
});
