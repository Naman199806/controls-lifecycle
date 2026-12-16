import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 232: the Me hub. Mock project (offline web build, you are the plant manager, u-sam). The overview, each tab
 * opening the existing page, my own contribution record, the company switch, and the phone.
 */
const shown = (page: Page, id: string) => page.getByTestId(id).filter({ visible: true });
const tabs = (page: Page) => page.getByRole("navigation", { name: "Me", exact: true }).filter({ visible: true });

test.describe("me hub @ 1440", () => {
  test("the overview: today, four KPIs, wins, 1:1 and setup on one screen", async ({ page }) => {
    await page.goto("/me");
    await expect(shown(page, "me-today")).toContainText("Stops to tag on my lines");
    await expect(shown(page, "me-today")).not.toContainText("Rounds due");           // nothing due is not listed
    await expect(page.getByTestId("me-kpi")).toHaveCount(4);
    await expect(shown(page, "me-kpis")).toContainText("No data yet");
    await expect(shown(page, "me-wins").getByRole("link", { name: "Capper jam fix" })).toBeVisible();
    await expect(shown(page, "me-one-on-one")).toContainText("Dana Cole");
    await expect(shown(page, "me-setup")).toContainText("See your numbers");
  });

  test("each tab opens the existing page", async ({ page }) => {
    await page.goto("/me");
    for (const [tab, heading] of [["My work", "My work"], ["Scorecard", "My scorecard"], ["Goals", "Goals"], ["Alerts", "My alerts"]]) {
      await tabs(page).getByRole("link", { name: tab, exact: true }).click();
      await expect(page.getByRole("heading", { level: 1, name: heading }).filter({ visible: true })).toBeVisible();
    }
    await expect(tabs(page).getByRole("link", { name: "Alerts" })).toHaveAttribute("aria-current", "page");
    await tabs(page).getByRole("link", { name: "Setup" }).click();
    await expect(page.getByRole("heading", { level: 1, name: /^Welcome/ }).filter({ visible: true })).toBeVisible();
  });

  test("my contribution record: I write my note, and the one-pager stays in the hub", async ({ page }) => {
    await page.goto("/me?tab=contribution");
    await expect(page.getByRole("heading", { level: 1, name: "Sam Reyes" })).toBeVisible();
    await page.getByRole("textbox", { name: "Note from Sam Reyes" }).fill("Proud of the capper work");
    await shown(page, "note-person").getByRole("button", { name: "Save note" }).click();
    await expect(shown(page, "note-person").getByRole("status")).toHaveText("Saved");
    await page.getByRole("link", { name: "My one-pager" }).click();
    await expect(shown(page, "one-pager")).toContainText("Proud of the capper work");
    await expect(page).toHaveURL(/\/me\?tab=contribution&view=one-pager/);
  });

  test("the company turned the record off: the tab says so", async ({ page }) => {
    await page.goto("/team/one-pagers");
    await page.getByRole("combobox", { name: "Who can use this" }).selectOption("off");
    await expect(page.getByText("turned off for this company")).toBeVisible();
    // Client-side navigation keeps the offline sample's switch.
    await page.evaluate(() => (window as unknown as { next: { router: { push(u: string): void } } }).next.router.push("/me?tab=contribution"));
    await expect(tabs(page)).toBeVisible();
    await expect(page.getByText("turned off for this company").filter({ visible: true })).toBeVisible();
  });
});

test.describe("me hub @ phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

  test("overview and my work fit the phone", async ({ page }) => {
    for (const [url, heading] of [["/me", "Me"], ["/me?tab=work", "My work"]]) {
      await page.goto(url);
      await expect(page.getByRole("heading", { level: 1, name: heading, exact: true })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    }
    const box = await tabs(page).getByRole("link", { name: "Overview" }).boundingBox();
    expect(box!.height).toBeGreaterThanOrEqual(44);
  });
});
