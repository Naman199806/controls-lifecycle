import { expect, test } from "@playwright/test";
import { GROUP_NAMES, routeGroup, seedUrls } from "../audit/routes";
import { nameProblems, settle, WIDTHS } from "../audit/a11y";

/**
 * Brief 272: what a screen reader announces. Every icon-only button has a name, every chart has a title and a text
 * view (249: "Show as table"), and every table has a caption, on every page of the crawl seed at 390 and 1440 px.
 */
test.describe.configure({ retries: 0 });

for (const group of GROUP_NAMES) {
  for (const width of WIDTHS) {
    test(`names: icon buttons, charts and tables are named (${group}, ${width}px)`, async ({ browser }, info) => {
      test.setTimeout(8 * 60_000);
      const urls = seedUrls().filter((u) => routeGroup(u) === group);
      const context = await browser.newContext({ viewport: { width, height: width < 600 ? 844 : 900 } });
      const problems: string[] = [];
      const queue = [...urls];
      await Promise.all(Array.from({ length: 3 }, async () => {
        const page = await context.newPage();
        for (let url = queue.shift(); url; url = queue.shift()) {
          await page.goto(url, { waitUntil: "domcontentloaded" });
          await settle(page);
          for (const p of await nameProblems(page)) problems.push(`${url}: ${p}`);
        }
      }));
      await context.close();
      await info.attach(`names-${group}-${width}.txt`, { body: problems.join("\n") || "clean", contentType: "text/plain" });
      expect(problems, `${problems.length} problem(s) across ${urls.length} pages:\n${problems.join("\n")}`).toEqual([]);
    });
  }
}
