import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 236: one number, shown one way. For the seeded plant, Line 2's OEE and downtime are read from every page that
 * shows the line for the same week, and the strings must be identical. Each page's figure is found by the attributes
 * MetricValue puts on it (data-metric, data-owner, data-period).
 */
const AUTH = process.env.STACK_AUTH_URL ?? "http://127.0.0.1:9166";
const EMAIL = process.env.STACK_EMAIL ?? "demo.owner@lakeside-bottling.example";

async function signIn(page: Page) {
  await page.goto("/plants");
  await page.getByLabel("Work email").fill(EMAIL);
  await page.getByRole("button", { name: "Email me a sign-in link" }).click();
  await expect(page.getByText(`Check ${EMAIL} for a sign-in link`)).toBeVisible();
  const res = await page.request.get(`${AUTH}/_test/magic-link?email=${encodeURIComponent(EMAIL)}`);
  await page.goto((await res.json()).link);
  await expect(page).toHaveURL(/\/plants$/);
}

async function shown(page: Page, lineId: string, metric: string) {
  const found = page.locator(`[data-metric="${metric}"][data-owner="${lineId}"][data-period]`).filter({ visible: true });
  await expect(found.first()).toBeVisible();
  const period = await found.first().getAttribute("data-period");
  return `${period}: ${(await found.first().textContent())?.trim()}`;
}

test("a line's OEE and downtime read the same on every page that shows them", async ({ page }) => {
  await signIn(page);
  await page.getByRole("main").getByRole("link", { name: "Lakeside Bottling" }).first().click();
  await expect(page).toHaveURL(/\/plants\/[0-9a-f-]{36}$/);
  const plantId = page.url().split("/plants/")[1];
  await page.getByRole("link", { name: /Line 2/ }).filter({ visible: true }).first().click();
  await expect(page).toHaveURL(/\/lines\/[0-9a-f-]{36}$/);
  const lineId = page.url().split("/lines/")[1];

  const pages = {
    "plant overview": `/plants/${plantId}/overview`,
    "plant hub lines": `/plant/${plantId}?tab=lines`,
    "weekly review": `/lines/${lineId}/review`,
  };
  for (const metric of ["oee", "downtime_minutes"]) {
    const read: Record<string, string> = {};
    for (const [name, url] of Object.entries(pages)) {
      await page.goto(url);
      read[name] = await shown(page, lineId, metric);
    }
    expect(new Set(Object.values(read)).size, `${metric}: ${JSON.stringify(read)}`).toBe(1);
  }
});
