import { appendFileSync, mkdirSync, writeFileSync } from "node:fs";
import type { FullResult, Reporter, Suite, TestCase } from "@playwright/test/reporter";

/**
 * Brief 269: a test that failed and then passed on the CI retry is green but not healthy. List each one in the job
 * summary (and as a workflow warning) so it gets fixed, and write flaky-tests/<shard>.json for the weekly roll-up.
 */
export default class FlakySummary implements Reporter {
  private root?: Suite;
  onBegin(_config: unknown, suite: Suite) { this.root = suite; }
  async onEnd(_result: FullResult) {
    const flaky: TestCase[] = (this.root?.allTests() ?? []).filter((t) => t.outcome() === "flaky");
    if (flaky.length === 0) return;
    const rows = flaky.map((t) => ({
      title: t.titlePath().filter(Boolean).slice(1).join(" › "),
      file: t.location.file.replace(/^.*tests[\\/]browser[\\/]/, "").replace(/\\/g, "/"),
      project: t.parent.project()?.name ?? "",
      attempts: t.results.length,
      firstError: (t.results[0]?.error?.message ?? "").split("\n").find((l) => l.trim()) ?? "",
    }));
    for (const r of rows) console.log(`::warning title=Flaky test (passed on retry)::${r.file} › ${r.title}`);
    mkdirSync("flaky-tests", { recursive: true });
    writeFileSync(`flaky-tests/${process.env.FLAKY_LABEL ?? "run"}.json`, JSON.stringify(rows, null, 2));
    const summary = process.env.GITHUB_STEP_SUMMARY;
    if (summary) {
      const lines = [
        `### Flaky tests (${rows.length}): passed only on retry`,
        "",
        "| Test | File | First failure |",
        "|---|---|---|",
        ...rows.map((r) => `| ${r.title.replace(/\|/g, "\\|")} | \`${r.file}\` | ${r.firstError.slice(0, 120).replace(/\|/g, "\\|")} |`),
        "",
      ];
      appendFileSync(summary, lines.join("\n"));
    }
  }
}
