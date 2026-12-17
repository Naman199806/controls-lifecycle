import { expect, test } from "@playwright/test";
import { badText, crawl, format, mainRendered, normalise } from "../audit/crawl";
import { appRoutes, seedUrl, seedUrls } from "../audit/routes";

/**
 * Brief 112: the permanent crawl. Starts at every route under apps/web/app (dynamic segments filled
 * from the mock seed), follows every internal link and fails on console errors, page errors,
 * same-origin 4xx/5xx, Next.js 404 pages, "undefined" / "NaN" / "[object Object]" / "Invalid Date",
 * page-level horizontal scroll and an empty <main>. One test per width so the three run in parallel.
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

test.describe.configure({ retries: 0 });   // a crawl retry would not fit in the CI job; the crawl reports every finding at once

// Brief 239: no persona meets a page that renders nothing. Seed routes only: the link crawl above covers the rest.
for (const persona of ["engineer", "manager", "maintenance", "quality", "controls"]) {
  test(`as ${persona}: every page renders something within 5 s`, async ({ browser }) => {
    test.setTimeout(8 * 60_000);
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    await context.addInitScript((who) => window.localStorage.setItem("cl.persona.v1", JSON.stringify({ persona: who })), persona);
    const queue = seedUrls();
    const blank: string[] = [];
    await Promise.all(Array.from({ length: 4 }, async () => {
      const page = await context.newPage();
      for (let url = queue.shift(); url; url = queue.shift()) {
        await page.goto(url, { waitUntil: "domcontentloaded" });
        await page.waitForFunction(mainRendered, null, { timeout: 5_000 }).catch(() => blank.push(url));
      }
    }));
    await context.close();
    expect(blank, `blank as ${persona}: ${blank.join(", ")}`).toEqual([]);
  });
}

for (const width of WIDTHS) {
  test(`crawl at ${width}px: no broken page`, async ({ browser }, info) => {
    test.setTimeout(18 * 60_000);   // more pages since briefs 123-132
    const context = await browser.newContext({ viewport: { width, height: 900 } });
    const { visited, findings } = await crawl(context, { seeds: seedUrls(), width, concurrency: 6 });
    await context.close();
    await info.attach(`crawl-${width}.json`, { body: JSON.stringify({ visited, findings }, null, 2), contentType: "application/json" });
    // The live seed (scripts/seed_demo.py) is one plant with two lines, much smaller than the mock seed.
    expect(visited.length).toBeGreaterThan(info.project.name === "live" ? 40 : 100);
    expect(findings, `${findings.length} problems on ${visited.length} pages:\n${format(findings)}`).toEqual([]);
  });
}
