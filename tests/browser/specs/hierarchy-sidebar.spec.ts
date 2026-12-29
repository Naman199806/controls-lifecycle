import { expect, test, type Locator, type Page } from "@playwright/test";

/**
 * Brief 231: the sidebar's five sections, the merged pages' tabs, company › plant › department › line, and the
 * stand-in addresses. Mock project (offline web build). The file name ends in sidebar.spec.ts so the mock project of
 * the lead-owned playwright config picks it up.
 */
const primary = (page: Page) => page.getByRole("navigation", { name: "Primary" });
/** Brief 375: the sections sit under All pages. */
async function openAll(page: Page, within: Locator = primary(page)) {
  const all = within.getByRole("button", { name: /^All pages/ });
  if ((await all.getAttribute("aria-expanded")) === "false") await all.click();
}
const section = (page: Page, key: string) => primary(page).locator(`[data-nav-section="${key}"]`);

async function ready(page: Page) {
  await expect(primary(page).locator("[data-nav-ready]")).toHaveAttribute("data-nav-ready", "true");
}

test("Me, the department's section and Setup; a line owner's section is production's row (brief 246)", async ({ page }) => {
  await page.goto("/");
  await ready(page);
  await openAll(page);
  await expect(primary(page).locator("[data-nav-section] > button > span:first-child")).toHaveText(["Me", "Production", "Setup", "Other pages"]);
  await expect(section(page, "area").getByRole("link")).toHaveText(["My lines", "Tickets", "Floor view", "Operator rounds", "Changeovers", /^Weekly review/, "Line book", "Projects"]);
  await expect(section(page, "me").getByRole("link")).toHaveText(["My overview", "My work", "My scorecard", "My contribution", "My goals", /^My alerts/]);
});

test("Review is a tab of Weekly review, and both addresses still open", async ({ page }) => {
  await page.goto("/lines/line-a1/review");
  const tabs = page.getByRole("navigation", { name: "Weekly review tabs" });
  await expect(tabs.getByRole("link", { name: "Weekly review" })).toHaveAttribute("aria-current", "page");
  await tabs.getByRole("link", { name: /^Review/ }).click();
  await expect(page).toHaveURL(/\/review$/);
  await expect(page.getByRole("heading", { level: 1, name: "Review queue" })).toBeVisible();
});

test("the breadcrumb walks company, plant, department, line", async ({ page }) => {
  await page.goto("/lines/line-a1");
  const crumbs = page.getByRole("navigation", { name: "Breadcrumb" });
  await expect(crumbs.locator("[data-crumb]")).toHaveCount(4);
  expect(await crumbs.locator("[data-crumb]").evaluateAll((els) => els.map((e) => e.getAttribute("data-crumb")))).toEqual(["company", "plant", "department", "line"]);
  await crumbs.getByRole("button", { name: "Switch department" }).click();
  await page.getByRole("menu", { name: "Switch department" }).getByRole("menuitem", { name: "Quality" }).click();
  await expect(page).toHaveURL(/\/departments\/dept-quality$/);
  await expect(crumbs.locator('[aria-current="location"]')).toHaveText("Quality");
});

test("addresses whose page is not built yet open a page that is", async ({ page }) => {
  for (const path of ["/me", "/my-lines", "/plant", "/plant/plant-akron"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 }).first(), path).toBeVisible();
    await expect(page.getByText("This page could not be found"), path).toHaveCount(0);
  }
});
