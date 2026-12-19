import { expect, test } from "@playwright/test";
import { GROUP_NAMES, routeGroup, seedUrls } from "../audit/routes";
import { describe, runAxe, settle, THEMES, useTheme, WIDTHS, type Finding } from "../audit/a11y";

/**
 * Briefs 248 and 272: axe on every route of the crawl seed, one test per route group, width (390, 1440) and theme
 * (light, sunlight). Zero serious or critical findings is the gate: CI fails on any new one. The report names rule,
 * page, width, theme and the first offending element so a failure is fixable from the log alone.
 */
test.describe.configure({ retries: 0 });

for (const group of GROUP_NAMES) {
  for (const width of WIDTHS) {
    for (const theme of THEMES) {
      test(`axe: no serious or critical issues (${group}, ${width}px, ${theme})`, async ({ browser }, info) => {
        test.setTimeout(10 * 60_000);
        const urls = seedUrls().filter((u) => routeGroup(u) === group);
        const context = await browser.newContext({ viewport: { width, height: width < 600 ? 844 : 900 }, hasTouch: width < 600 });
        const problems: Finding[] = [];
        const queue = [...urls];
        await Promise.all(Array.from({ length: 3 }, async () => {
          const page = await context.newPage();
          await useTheme(page, theme);
          for (let url = queue.shift(); url; url = queue.shift()) {
            await page.goto(url, { waitUntil: "domcontentloaded" });
            await settle(page);
            problems.push(...await runAxe(page, theme, width));
          }
        }));
        await context.close();
        const lines = problems.map(describe);
        await info.attach(`axe-${group}-${width}-${theme}.txt`, { body: lines.join("\n") || "clean", contentType: "text/plain" });
        expect(lines, `${lines.length} problem(s) across ${urls.length} pages:\n${lines.join("\n")}`).toEqual([]);
      });
    }
  }
}
