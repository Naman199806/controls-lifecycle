import { expect, test, type Page } from "@playwright/test";
import { paint } from "./settle";

/**
 * Line owner cockpit (brief 123) in mock mode at 1440 and 390: the line overview opens on how the line is doing and
 * what to do today. Filler line 1 has a week of data; Packaging line 2 has none, so every card says what to connect.
 * COCKPIT_SCREENSHOTS=1 also saves 1440 and 390 screenshots to docs/screenshots/123/.
 */
const SHOTS = process.env.COCKPIT_SCREENSHOTS === "1";
const shot = async (page: Page, name: string) => {
  if (!SHOTS) return;
  const vp = page.viewportSize() ?? { width: 1440, height: 900 };
  for (const [w, h, tag] of [[1440, 900, "desktop-1440"], [390, 844, "mobile-390"]] as const) {
    await page.setViewportSize({ width: w, height: h });
    await paint(page);
    await page.screenshot({ path: `../../docs/screenshots/123/${name}-${tag}.png`, fullPage: true });
  }
  await page.setViewportSize(vp);
};
const visible = { visible: true } as const;
/** Brief 143: the cockpit moved under the line Overview's "Show details" (the answer comes first). */
async function openDetails(page: Page) {
  // Wait for the page's answer first, so the click lands on the hydrated page, then make sure it opened.
  await expect(page.locator("[data-answer]").filter(visible)).toBeVisible();
  const details = page.locator("details[data-details]").filter({ hasText: "Show details" }).filter(visible).first();
  await expect(async () => {
    if (!(await details.evaluate((d) => (d as HTMLDetailsElement).open))) await details.locator(":scope > summary").click();
    expect(await details.evaluate((d) => (d as HTMLDetailsElement).open)).toBe(true);
  }).toPass();
}

test.describe("line owner cockpit", () => {
  test("desktop: health, top losses, do today with reasons, what changed", async ({ page }) => {
    await page.goto("/lines/line-a1");
    await expect(page.getByRole("heading", { name: "How is Filler line 1 doing this week?", level: 1 })).toBeVisible();
    await openDetails(page);
    const cockpit = page.getByRole("region", { name: "Line cockpit" }).filter(visible);

    const health = cockpit.getByRole("region", { name: "Line health" });
    await expect(health).toContainText("Amber");
    await expect(health).toContainText("82%");
    await expect(health).toContainText("Up 2.5 points against last week");

    const losses = cockpit.getByRole("region", { name: "Top losses this week" });
    await expect(losses.getByRole("listitem")).toHaveCount(3);
    await expect(losses.getByRole("listitem").first()).toContainText("Cap jam");
    await expect(losses.getByRole("listitem").first()).toContainText("$39,000");
    await expect(losses.getByRole("link", { name: "Fault history" }).first()).toHaveAttribute("href", "/machines/mach-press/history");

    const today = cockpit.getByRole("list", { name: "Do today list" });
    await expect(today.getByRole("listitem")).toHaveCount(6);
    await expect(today.getByRole("listitem").first()).toContainText("Filler PLC cell faulted: infeed jam");
    await expect(today.getByRole("listitem").first()).toContainText("severity 1");
    await expect(today.getByRole("listitem").nth(2)).toContainText("discontinued and has no spare");
    await expect(today.getByRole("listitem").nth(1)).toContainText("waiting for your review");

    await expect(cockpit.getByRole("region", { name: "Projects" })).toContainText("Filler fixture retrofit");
    const changed = cockpit.getByRole("region", { name: "What changed", exact: true });
    await expect(changed).toContainText("Filler stops on low air pressure");
    await expect(changed).toContainText("3 rungs changed");
    await expect(changed).toContainText("Fill temperature above limit");

    await cockpit.getByRole("button", { name: "Preview morning digest" }).click();
    await expect(cockpit.getByRole("region", { name: "Morning digest" })).toContainText("Filler line 1: OEE 82%, amber. 6 things to do today");
    await shot(page, "cockpit");
  });

  test("a line with no data says exactly what to connect and hides the projects card", async ({ page }) => {
    await page.goto("/lines/line-a2");
    await openDetails(page);
    const cockpit = page.getByRole("region", { name: "Line cockpit" }).filter(visible);
    await expect(cockpit.getByRole("region", { name: "Line health" })).toContainText("No data");
    await expect(cockpit).toContainText("Upload a MES production and downtime export");
    await expect(cockpit).toContainText("Nothing needs you today");
    await expect(cockpit).toContainText("Upload a PLC project");
    await expect(cockpit.getByRole("region", { name: "Projects" })).toHaveCount(0);
    await shot(page, "cockpit-empty");
  });

  test("phone: nothing scrolls sideways and every tap target is at least 40px", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/lines/line-a1");
    await openDetails(page);
    const cockpit = page.getByRole("region", { name: "Line cockpit" }).filter(visible);
    const today = cockpit.getByRole("list", { name: "Do today list" });
    await expect(today.getByRole("listitem")).toHaveCount(6);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1)).toBe(true);
    for (const link of await today.getByRole("link").all()) {
      const box = await link.boundingBox();
      expect(box?.height ?? 0).toBeGreaterThanOrEqual(40);
    }
    await expect(cockpit.getByRole("region", { name: "Line health" })).toContainText("Amber");
    await expect(cockpit.getByRole("region", { name: "Top losses this week" })).toContainText("$39,000");
  });
});
