import { expect, test, type Page } from "@playwright/test";
import { pageForPath } from "../../../apps/web/features/access/logic";
import matrix from "../../../apps/web/features/access/matrix.json";
import { appRoutes, seedUrl } from "../audit/routes";
import { isAllowed, loadAllowlist, watch, type ConsoleFinding } from "../audit/console";

/**
 * Brief 265: zero console errors. Every route in the access matrix, as each of the 8 departments, at 390 and 1440 px.
 * Fails on console errors and warnings, page errors, failed requests, 4xx/5xx other than expected 403/404, and React
 * hydration or key warnings. Third-party noise goes in audit/console-allowlist.txt with a reason per line.
 */
const TENANT = ["cl.active-tenant.v1", "0193a000-0000-7000-8000-00000000acme"] as const;
const VIEWER_KEY = "rl.access.viewer";
const LEVEL: Record<string, string> = { plant_leadership: "manager", production: "lead", maintenance: "individual", quality: "individual", controls: "individual", process_engineering: "lead", continuous_improvement: "lead", npi: "individual" };
const WIDTHS = [390, 1440];

/** Routes the matrix covers (sign-in and tokened pages have no department), with mock ids filled in. */
const urls = appRoutes().map(seedUrl).filter((u): u is string => !!u && !!pageForPath(u));

test.describe.configure({ retries: 0 });

const allow = loadAllowlist();

test("the allowlist says why for every line", () => {
  expect(() => loadAllowlist()).not.toThrow();
  expect(urls.length).toBeGreaterThan(50);
});

for (const department of matrix.departments) {
  for (const width of WIDTHS) {
    test(`${department} @ ${width}: every page loads with a clean console`, async ({ browser }, info) => {
      test.setTimeout(10 * 60_000);
      const context = await browser.newContext({ viewport: { width, height: width < 600 ? 844 : 900 } });
      const who = { department, level: LEVEL[department] };
      await context.addInitScript(([key, value, tk, tv]) => {
        window.localStorage.setItem(key, value);
        window.localStorage.setItem(tk, tv);
      }, [VIEWER_KEY, JSON.stringify(who), ...TENANT] as const);
      const findings: ConsoleFinding[] = [];
      const queue = [...urls];
      await Promise.all(Array.from({ length: 3 }, async () => {
        const page = await context.newPage();
        let at = "";
        watch(page, () => at, findings);
        for (let url = queue.shift(); url; url = queue.shift()) {
          at = url;
          await visit(page, url);
        }
        await page.close();
      }));
      await context.close();
      const bad = findings.filter((f) => !isAllowed(f, allow));
      const lines = [...new Set(bad.map((f) => `${f.kind} on ${f.url}: ${f.detail}`))];
      await info.attach(`console-${department}-${width}.txt`, { body: lines.join("\n") || "clean", contentType: "text/plain" });
      expect(lines, `${lines.length} finding(s) across ${urls.length} pages:\n${lines.join("\n")}`).toEqual([]);
    });
  }
}

async function visit(page: Page, url: string) {
  await page.goto(url, { waitUntil: "domcontentloaded" }).catch(() => undefined);
  await page.locator("main").first().waitFor({ timeout: 8_000 }).catch(() => undefined);
  await page.waitForLoadState("networkidle", { timeout: 5_000 }).catch(() => undefined);
}

test("the gate catches what it should and lets expected statuses through", async ({ page }) => {
  const findings: ConsoleFinding[] = [];
  watch(page, () => "/probe", findings);
  await page.goto("/plants", { waitUntil: "domcontentloaded" });
  await page.evaluate(async () => {
    console.error("Warning: Each child in a list should have a unique \"key\" prop.");
    console.warn("Warning: Text content did not match. Server: a Client: b");
    console.error("plain error");
    await Promise.all([fetch("/definitely-missing-265"), fetch("/definitely-missing-265.json")]);
  });
  await expect.poll(() => findings.filter((f) => f.kind === "react-warning").length).toBe(2);
  const kinds = findings.map((f) => f.kind);
  expect(kinds.filter((k) => k === "react-warning")).toHaveLength(2);
  expect(kinds).toContain("console-error");
  expect(kinds).not.toContain("http-error");               // 404 is an expected page
  expect(findings.filter((f) => isAllowed(f, loadAllowlist()))).toEqual([]);
});
