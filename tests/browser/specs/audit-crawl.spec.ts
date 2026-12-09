import { expect, test } from "@playwright/test";
import { badText, crawl, format, normalise } from "../audit/crawl";
import { appRoutes, GROUP_NAMES, routeGroup, seedUrl, seedUrls } from "../audit/routes";

/**
 * Brief 112: the permanent crawl. Starts at every route under apps/web/app (dynamic segments filled
 * from the mock seed), follows every internal link and fails on console errors, page errors,
 * same-origin 4xx/5xx, Next.js 404 pages, "undefined" / "NaN" / "[object Object]" / "Invalid Date",
 * page-level horizontal scroll and an empty <main>. One test per width and route group (brief 132) so they run in
 * parallel and each stays under 6 minutes; a group visits only the pages of its own group.
 */
const WIDTHS = [1440, 768, 390];

test.describe("audit crawl helpers", () => {
  test("route list covers app/ and fills mock ids", () => {
    const routes = appRoutes();
    expect(routes).toContain("/lines/[id]/engineering/fmea/[fmeaId]");
    expect(seedUrl("/machines/[id]/performance")).toBe("/machines/mach-press/performance");
    expect(seedUrl("/lines/[id]/sops/[sopId]")).toBe("/lines/line-a1/sops/sop-capjam");
    expect(seedUrl("/floor/t/[token]")).toBeUndefined();
    expect(seedUrls(false).length).toBeGreaterThan(60);
    expect(seedUrls(true).every((u) => !u.includes("line-a1"))).toBe(true);
  });

  test("every route belongs to exactly one crawl group, and the groups cover every seed", () => {
    const all = seedUrls(false);
    const byGroup = GROUP_NAMES.map((g) => seedUrls(false, g));
    expect(byGroup.flat().sort()).toEqual([...all].sort());
    expect(byGroup.every((urls) => urls.length > 0)).toBe(true);
    expect(routeGroup("/lines/line-a1/hub")).toBe("lines");
    expect(routeGroup("/machines/mach-press?tab=parts")).toBe("machines");
    expect(routeGroup("/settings/team")).toBe("admin");
    expect(routeGroup("/")).toBe("other");
    expect(routeGroup("/some-new-area")).toBe("other");
  });

  test("link filter and bad-text detector", () => {
    const o = "http://localhost:3100";
    expect(normalise("/lines/line-a1#x", o)).toBe("/lines/line-a1");
    expect(normalise("https://example.com/a", o)).toBeUndefined();
    expect(normalise("/report.pdf", o)).toBeUndefined();
    expect(badText("MTBF NaN h")).toMatch(/NaN/);
    expect(badText("Last seen Invalid Date")).toMatch(/Invalid Date/);
    expect(badText("Undefined behaviour is undefinedly fine")).toBeUndefined();
    expect(badText("All good")).toBeUndefined();
  });
});

for (const group of GROUP_NAMES) {
  for (const width of WIDTHS) {
    test(`crawl ${group} at ${width}px: no broken page`, async ({ browser }, info) => {
      test.setTimeout(6 * 60_000);
      const seeds = seedUrls(undefined, group);
      test.skip(seeds.length === 0, `no ${group} route has a seed in this mode`);   // the live seed has no ids
      const context = await browser.newContext({ viewport: { width, height: 900 } });
      const { visited, findings } = await crawl(context, { seeds, width, concurrency: 6, filter: (u) => routeGroup(u) === group });
      await context.close();
      await info.attach(`crawl-${group}-${width}.json`, { body: JSON.stringify({ visited, findings }, null, 2), contentType: "application/json" });
      // Every seeded page of the group was reached (the live seed is smaller than the mock seed, so only "some" there).
      expect(visited.length).toBeGreaterThanOrEqual(info.project.name === "live" ? 1 : seeds.length);
      expect(findings, `${findings.length} problems on ${visited.length} pages:\n${format(findings)}`).toEqual([]);
    });
  }
}
