import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 273: one KPI, one number, on every page. Mock project (offline web build).
 * Every page draws a KPI with MetricValue, which stamps data-metric / data-owner / data-period on the number. Visit the
 * pages that show line and plant numbers, group what they print by (kpi, owner, period) and require each group to read
 * exactly the same everywhere. A different period or owner is a different group, so a rolling window never has to match
 * a calendar week; it just may not claim the same period. The arithmetic across the API is in
 * tests/e2e/test_numbers_agree.py (real Postgres, a plant west of UTC, the year end).
 */
const PAGES = ["/my-lines", "/plants", "/plant", "/company", "/lines/line-a1", "/lines/line-a1/kpis", "/lines/line-a1/review", "/plant/plant-akron", "/plant/plant-akron/review", "/me", "/"];

type Seen = { kpi: string; owner: string; period: string; text: string; page: string };

async function read(page: Page, path: string): Promise<Seen[]> {
  const res = await page.goto(path, { waitUntil: "domcontentloaded" });
  if (!res || res.status() >= 400) return [];
  await page.waitForLoadState("networkidle").catch(() => undefined);
  return page.$$eval("[data-metric][data-owner][data-period]", (els, where) =>
    els.map((e) => ({
      kpi: e.getAttribute("data-metric") ?? "", owner: e.getAttribute("data-owner") ?? "",
      period: e.getAttribute("data-period") ?? "", text: (e.textContent ?? "").trim(), page: where,
    })), path);
}

test.describe("numbers agree across pages", () => {
  test("the same KPI of the same owner and period reads the same on every page", async ({ page }) => {
    const seen: Seen[] = [];
    for (const path of PAGES) seen.push(...(await read(page, path)));
    const groups = new Map<string, Seen[]>();
    for (const s of seen) {
      if (!s.text) continue;
      const key = `${s.kpi}|${s.owner}|${s.period}`;
      groups.set(key, [...(groups.get(key) ?? []), s]);
    }
    const shared = [...groups.entries()].filter(([, v]) => new Set(v.map((x) => x.page)).size > 1);
    expect(shared.length, "at least one number is shown on two pages, or this test proves nothing").toBeGreaterThan(0);
    for (const [key, v] of shared) {
      const texts = new Set(v.map((x) => x.text));
      expect(texts.size, `${key} reads ${JSON.stringify(v.map((x) => `${x.page}: ${x.text}`))}`).toBe(1);
    }
  });
});
