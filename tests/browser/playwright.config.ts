import { defineConfig, devices } from "@playwright/test";

/**
 * Browser tests of the investor demo (docs/demo-script.md).
 *
 * Projects
 * - mock:      production build of apps/web with no API configured (offline mock data). Runs everywhere.
 * - api-error: dev server of apps/web pointed at a fake API origin that Playwright answers with a 500,
 *              to check ErrorNotice shows code + request_id. Needs no API either.
 * - stack:     the full stack from `make up` + `scripts/seed_demo.py`. Skipped unless DEMO_STACK=1.
 *
 * The two web servers use different Next output folders (`next start` reads `.next`, `next dev` writes
 * `.next/dev`), so they can run side by side from the same apps/web checkout.
 */
const STACK = process.env.DEMO_STACK === "1";
/** Brief 112 live-path audit: the audit specs against a web app wired to the real API (see tests/browser/audit/README.md). */
const LIVE = process.env.LIVE_API === "1";
const MOCK_PORT = Number(process.env.MOCK_PORT ?? 3100);
const ERROR_PORT = Number(process.env.ERROR_PORT ?? 3101);
import { FAKE_API } from "./fixtures/demo-data";
import { API_ERROR_SPECS, DORMANT_SPECS, JOURNEY_SPECS, LIVE_SPECS, MOCK_SPECS, NOT_MOCK, PERF_SPECS, STACK_SPECS } from "./projects";
const WEB = "../../apps/web";

// Mock mode means no API and no Supabase: blank them even if the caller's shell has them set.
const mockEnv = { NEXT_PUBLIC_INGEST_URL: "", NEXT_PUBLIC_SUPABASE_URL: "", NEXT_PUBLIC_SUPABASE_ANON_KEY: "", NEXT_TELEMETRY_DISABLED: "1" };

export default defineConfig({
  testDir: "./specs",
  outputDir: "./test-results",
  timeout: 30_000,
  expect: { timeout: 10_000 },
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  // CI: the flaky-summary reporter lists every test that only passed on its retry (brief 269). FLAKE_JSON=<file> adds a JSON report.
  reporter: [
    ["list"],
    ...(process.env.CI ? ([["html", { open: "never" }], ["./reporters/flaky-summary.ts"]] as const) : []),
    ...(process.env.FLAKE_JSON ? ([["json", { outputFile: process.env.FLAKE_JSON }]] as const) : []),
  ],
  use: {
    screenshot: "only-on-failure",
    trace: "on-first-retry",
    viewport: { width: 1440, height: 900 },
  },
  projects: [

    { name: "mock", testMatch: MOCK_SPECS, testIgnore: [...NOT_MOCK, ...DORMANT_SPECS], use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 }, baseURL: `http://localhost:${MOCK_PORT}` } },
    // Timing budgets run alone (`--workers=1`): next to the crawl they would measure the runner, not the page.
    { name: "perf", testMatch: PERF_SPECS, use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 }, baseURL: `http://localhost:${MOCK_PORT}` } },
    { name: "journeys", testDir: "./specs/journeys", testMatch: JOURNEY_SPECS, use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 }, baseURL: `http://localhost:${MOCK_PORT}` } },
    { name: "api-error", testMatch: API_ERROR_SPECS, use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 }, baseURL: `http://localhost:${ERROR_PORT}` } },
    ...(LIVE
      ? [{ name: "live", testMatch: LIVE_SPECS, use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 }, baseURL: process.env.LIVE_WEB_URL ?? "http://localhost:3102" } }]
      : []),
    ...(STACK
      ? [{ name: "stack", testMatch: STACK_SPECS, use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 }, baseURL: process.env.DEMO_WEB_URL ?? "http://localhost:3000" } }]
      : []),
  ],
  webServer: STACK || LIVE
    ? undefined
    : [
        {
          command: process.env.SKIP_WEB_BUILD === "1" ? `npx next start -p ${MOCK_PORT}` : `npm run build && npx next start -p ${MOCK_PORT}`,
          cwd: WEB,
          url: `http://localhost:${MOCK_PORT}/plants`,
          env: mockEnv,
          timeout: 240_000,
          reuseExistingServer: !process.env.CI,
          stdout: "ignore",
          stderr: "pipe",
        },
        {
          command: `npx next dev -p ${ERROR_PORT}`,
          cwd: WEB,
          url: `http://localhost:${ERROR_PORT}/plants`,
          env: { ...mockEnv, NEXT_PUBLIC_INGEST_URL: FAKE_API },
          timeout: 180_000,
          reuseExistingServer: !process.env.CI,
          stdout: "ignore",
          stderr: "pipe",
        },
      ],
});
