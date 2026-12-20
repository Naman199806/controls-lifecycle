/**
 * Which spec file runs in which Playwright project (brief 298). The config globs by file name instead of listing every
 * spec in one long regex, so two branches that each add a spec no longer edit the same line.
 *
 * Name a spec for the project it belongs to:
 *   specs/<name>.spec.ts               mock: production build of apps/web, offline sample data (the default, nothing to register)
 *   specs/<name>.api-error.spec.ts     api-error: dev server whose API answers 500 (also the older error-notice.spec.ts)
 *   specs/<name>.perf.spec.ts          perf: timing budgets, run alone with --workers=1 (these also run in mock unless named so)
 *   specs/<name>.stack.spec.ts         stack: only with DEMO_STACK=1, against the real stack
 *   specs/<name>.live.spec.ts          live: only with LIVE_API=1
 *   specs/journeys/<name>.journey.spec.ts   journeys
 * `demo.spec.ts`, `perf-budget.spec.ts` and `audit-(crawl|interactions).spec.ts` run in a second project as well (below).
 */
const TOP = String.raw`specs[\\/][^\\/]+`;
const ext = (suffix: string) => new RegExp(`${TOP}\\.${suffix}\\.spec\\.ts$`);

export const API_ERROR_SPECS = [ext("api-error"), /specs[\\/]error-notice\.spec\.ts$/];
export const PERF_SPECS = [ext("perf"), /specs[\\/]perf-budget\.spec\.ts$/];
export const LIVE_SPECS = [ext("live"), /specs[\\/]audit-(crawl|interactions)\.spec\.ts$/];
export const STACK_SPECS = [ext("stack"), /specs[\\/]demo\.spec\.ts$/];
export const JOURNEY_SPECS = /specs[\\/]journeys[\\/][^\\/]+\.journey\.spec\.ts$/;

/** mock: every top-level spec, except the ones that belong only to another project. */
export const MOCK_SPECS = new RegExp(`${TOP}\\.spec\\.ts$`);
export const NOT_MOCK = [ext("api-error"), ext("stack"), ext("live"), ext("perf"), /specs[\\/]error-notice\.spec\.ts$/];

/**
 * Specs that were never in any project when this file replaced the list (found by brief 298): they exist, say "mock
 * project" in their header, and have never run in CI. They stay out so this change moves no test. Take a name out of
 * this list in the PR that checks it passes; do not add to it.
 */
export const DORMANT_SPECS = [
  "admin-health", "alerts-quality", "chart-kit", "connection-kit", "explain-number", "failure-modes", "handover-two-minutes",
  "live-alerts", "live-kpis", "notifications-reach-people", "numbers-agree", "org-chart", "papercuts-wins", "tables-finish",
].map((n) => new RegExp(`specs[\\\\/]${n}\\.spec\\.ts$`));
