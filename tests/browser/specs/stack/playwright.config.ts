import { defineConfig, devices } from "@playwright/test";

/**
 * Real-stack browser tests (brief 166): the built web app against the real API, Postgres and inline jobs, with the
 * demo tenant seeded. `python tests/stack/stack.py run` starts everything and runs this config from tests/browser:
 *
 *   npx playwright test -c specs/stack/playwright.config.ts --workers=1
 *
 * Spec files end in `.stack.ts` so the main config's `mock` project never picks them up. The stack's URLs come
 * from the environment (STACK_WEB_URL, STACK_AUTH_URL, STACK_EMAIL), set by stack.py.
 */
export default defineConfig({
  testDir: ".",
  testMatch: /\.stack\.ts$/,
  outputDir: "../../test-results/stack",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never", outputFolder: "../../playwright-report/stack" }]] : [["list"]],
  use: {
    ...devices["Desktop Chrome"],
    viewport: { width: 1440, height: 900 },
    baseURL: process.env.STACK_WEB_URL ?? "http://localhost:3166",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
});
