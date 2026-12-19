import { expect, test } from "@playwright/test";

/**
 * Brief 270: nothing unreachable, as a person sees it (the static scan is tests/reachability/test_reachability.py).
 * Every link in the sidebar opens a real page, and the pages that used to have no way in now have one.
 */

test("every sidebar link opens a page, not a 404", async ({ page, request }) => {
  await page.goto("/");
  const hrefs = await page.locator("nav a[href^='/']").evaluateAll((els) => [...new Set(els.map((e) => (e as HTMLAnchorElement).getAttribute("href")!.split("#")[0]))]);
  expect(hrefs.length).toBeGreaterThan(5);
  for (const h of hrefs) {
    const res = await request.get(h);
    expect(res.status(), `${h} should exist`).toBeLessThan(400);
  }
});

test("settings lists access, AI usage and product analytics", async ({ page }) => {
  await page.goto("/settings/team");
  const nav = page.getByRole("navigation", { name: "Settings" });
  for (const [label, href] of [["Page access", "/settings/access"], ["AI usage", "/settings/ai-usage"], ["Product analytics", "/settings/product-analytics"]]) {
    await expect(nav.getByRole("link", { name: label })).toHaveAttribute("href", href);
  }
});

test("admin pages link to each other", async ({ page, request }) => {
  await page.goto("/admin/pilots");
  const nav = page.getByRole("navigation", { name: "Admin" });
  await expect(nav.getByRole("link", { name: "Nudges" })).toBeVisible();
  const hrefs = await nav.locator("a").evaluateAll((els) => els.map((e) => (e as HTMLAnchorElement).getAttribute("href")!));
  for (const h of ["/admin/pipeline", "/admin/nudges", "/admin/adoption-funnel", "/go-live/pilots"]) expect(hrefs).toContain(h);
  for (const h of hrefs) expect((await request.get(h)).status(), h).toBeLessThan(400);
});

test("Connect data offers the input checks", async ({ page }) => {
  await page.goto("/add-data");
  await expect(page.getByText("Check your data").first()).toBeVisible();
});
