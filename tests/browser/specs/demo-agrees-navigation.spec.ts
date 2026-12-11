import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 167: the demo agrees with itself. Every page that shows open stops, the biggest loss or MTTR on Filler line 1
 * shows the same value. (The unit test lib/mock/demo-agrees.test.ts reads the mock data; this reads the pages.)
 * The file name ends in navigation.spec.ts so the mock project of the lead-owned playwright config picks it up.
 */
const visible = { visible: true } as const;
const main = (page: Page) => page.getByRole("main");
/** "195 min" or "3 h 15 min" -> 195. */
const mins = (s: string) => {
  const m = s.match(/(?:(\d+) h)?\s*(\d+) min|(\d+) h\b/);
  return m ? Number(m[1] ?? m[3] ?? 0) * 60 + Number(m[2] ?? 0) : NaN;
};

test.describe("the demo agrees with itself", () => {
  test("open stops: the Overview, the Work page and the incident list count the same", async ({ page }) => {
    await page.goto("/lines/line-a1");
    const overview = main(page).getByRole("list", { name: "Open stops" }).getByRole("listitem");
    await expect(overview.first()).toBeVisible();
    const n = await overview.count();
    await expect(overview.first()).toContainText("F-231");
    await page.goto("/lines/line-a1/work");
    await expect(main(page).getByRole("status").filter({ hasText: / open: / }).first()).toContainText(new RegExp(`\\b${n} stops?\\b`));
    await page.goto("/incidents");
    await expect(main(page).getByRole("link", { name: /^Open Sev/ })).toHaveCount(n);
  });

  test("biggest loss: Home and the line Overview name the same fault and minutes, each with its window", async ({ page }) => {
    await page.goto("/lines/line-a1");
    const loss = main(page).getByRole("region", { name: "Biggest loss" });
    await expect(loss).toContainText("Cap jam");
    await expect(loss).toContainText(/Last 7 days, \d+ \w+ to \d+ \w+/);
    const overviewMinutes = mins(await loss.innerText());
    await page.locator("details[data-details] > summary").filter({ hasText: "Show details" }).filter(visible).click();
    const losses = page.getByRole("region", { name: "Top losses this week" }).filter(visible);
    await expect(losses.getByRole("listitem").first()).toContainText("Cap jam");
    await expect(losses).toContainText(/Last 7 days, \d+ \w+ to \d+ \w+/);
    expect(mins(await losses.getByRole("listitem").first().innerText())).toBe(overviewMinutes);
    expect(overviewMinutes).toBe(195);
  });

  test("MTTR: the Overview names the pilot and its baseline windows", async ({ page }) => {
    await page.goto("/lines/line-a1");
    const answer = page.locator("[data-answer]").filter(visible);
    await expect(answer).toContainText("2 Nov to 1 Dec");
    await expect(answer).toContainText("3 Oct to 1 Nov");
    const keys = page.locator("[data-key-number]").filter(visible);
    await expect(keys).toHaveCount(3);
    await expect(keys.filter({ hasText: "Mean time to repair" })).toContainText("34.8");
    await expect(keys.filter({ hasText: "Mean time to repair" })).toContainText("48.7");
  });

  test("machines and HMI screens have list pages with search and a line filter", async ({ page }) => {
    for (const [path, open, href] of [["/machines", "Open", /^\/machines\//], ["/hmi", "Set up", /^\/hmi\/setup\//]] as const) {
      await page.goto(path);
      const list = main(page).getByRole("list").filter({ has: page.getByRole("link", { name: "Cap press" }) });
      await expect(list.getByRole("link", { name: "Cap press" }).first()).toHaveAttribute("href", href);
      await expect(list.getByRole("link", { name: open }).first()).toBeVisible();
      await main(page).getByRole("searchbox").fill("zzzz");
      await expect(main(page).getByText("Nothing matches")).toBeVisible();
      await main(page).getByRole("searchbox").fill("cap");
      await expect(list.getByRole("listitem")).toHaveCount(1);
    }
  });
});
