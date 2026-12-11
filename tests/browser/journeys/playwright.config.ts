import { defineConfig } from "@playwright/test";
import base from "../playwright.config";

/**
 * Brief 144 persona journeys, runnable on their own with only the mock web server (CI uses the shared config's
 * `journeys` project instead: `npx playwright test --project=journeys --workers=2`, brief 159):
 *
 *   cd tests/browser && npx playwright test -c journeys/playwright.config.ts
 *
 * Same offline mock build as the `mock` project (port 3100); only that web server is started.
 */
const mock = (base.projects ?? []).find((p) => p.name === "mock");
const servers = Array.isArray(base.webServer) ? base.webServer.slice(0, 1) : base.webServer;

export default defineConfig({
  ...base,
  testDir: "../specs/journeys",
  outputDir: "../test-results",
  timeout: 90_000,
  projects: [{ name: "journeys", testMatch: /\.journey\.spec\.ts/, use: { ...mock?.use } }],
  webServer: servers ? (Array.isArray(servers) ? servers.map((s) => ({ ...s, cwd: "../../../apps/web" })) : servers) : undefined,
});
