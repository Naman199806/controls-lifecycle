import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 268: every error has a way out. The offline demo can fail any page's data on purpose
 * (localStorage "racklore.test.failure", see apps/web/lib/api/failure-mode.ts). On 30 of the most-used pages:
 *  - a failed read shows a plain message, "Try again" where asking again helps, and a next step;
 *  - no infinite spinner, no blank page, no stack trace;
 *  - an empty answer never leaves the page blank.
 */
const PAGES = [
  "/plants", "/lines", "/machines", "/my-work", "/my-lines", "/tickets", "/work-orders", "/alerts", "/alerts/inbox",
  "/spares", "/sourcing", "/projects", "/reports", "/goals", "/installed-base", "/incidents", "/plant", "/team",
  "/review", "/roi", "/book", "/capture", "/walkdown", "/go-live", "/settings", "/settings/kpis", "/departments", "/migrate",
  "/upload", "/onboarding",
];
/** Pages that keep their data in the browser in the offline demo: there is no server read to fail, so they must simply stay usable. */
const LOCAL = new Set(["/tickets", "/my-work", "/work-orders", "/alerts/inbox", "/review", "/capture", "/onboarding"]);
const KEY = "racklore.test.failure";
const TRACE = /Traceback|at .*\.tsx?:\d+|TypeError|undefined is not/;

async function failWith(page: Page, mode: string, path: string) {
  await page.addInitScript(([k, m, p]) => window.localStorage.setItem(k, JSON.stringify({ mode: m, only: p })), [KEY, mode, path]);
}

for (const path of PAGES) {
  for (const mode of ["500", "timeout", "offline"] as const) {
    test(`${path} with ${mode}: plain message, next step, no stack trace`, async ({ page }) => {
      await failWith(page, mode, path);
      await page.goto(path);
      const main = page.locator("main#main");
      await expect(main).toBeVisible();
      if (LOCAL.has(path)) {
        await expect.poll(async () => ((await main.innerText()) || "").trim().length, { timeout: 15_000 }).toBeGreaterThan(20);
        await expect(main).not.toContainText(TRACE);
        return;
      }
      await expect(page.locator("[data-route-error], [role=alert]:not(#__next-route-announcer__)").first()).toBeVisible({ timeout: 15_000 });
      await expect(main).not.toContainText(TRACE);
      await expect(main.locator("[data-next-step], [data-route-error]").first()).toBeVisible();
      await expect(main.getByRole("button", { name: "Try again" }).first()).toBeVisible();
      await expect(main.locator('[role=progressbar], [aria-busy="true"]')).toHaveCount(0);
    });
  }

  test(`${path} with 403 or 404: says why and offers a way home, no dead end`, async ({ page }) => {
    await failWith(page, "403", path);
    await page.goto(path);
    const main = page.locator("main#main");
    await expect(main).toBeVisible();
    test.skip(LOCAL.has(path), "local-store page: no server read to refuse");
    await expect(page.locator("[role=alert]:not(#__next-route-announcer__)").first()).toContainText("You do not have access to this.", { timeout: 15_000 });
    await expect(main.locator("[data-next-step]").first()).toContainText("Ask an admin");
    await expect(main.getByRole("link", { name: "Go to Home" }).first()).toBeVisible();
    await expect(main).not.toContainText(TRACE);
  });

  test(`${path} with an empty answer is never blank`, async ({ page }) => {
    await failWith(page, "empty", path);
    await page.goto(path);
    const main = page.locator("main#main");
    await expect(main).toBeVisible();
    await expect.poll(async () => ((await main.innerText()) || "").trim().length, { timeout: 15_000 }).toBeGreaterThan(20);
    await expect(main).not.toContainText(TRACE);
  });
}

test("Try again on a failed page loads it once the problem is gone", async ({ page }) => {
  await failWith(page, "500", "/plants");
  await page.goto("/plants");
  const retry = page.locator("main#main").getByRole("button", { name: "Try again" }).first();
  await expect(retry).toBeVisible({ timeout: 15_000 });
  await page.evaluate((k) => window.localStorage.removeItem(k), KEY);
  await retry.click();
  await expect(page.locator("main#main [role=alert]")).toHaveCount(0);
});
