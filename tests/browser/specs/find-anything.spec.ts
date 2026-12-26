import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 175: find anything in two keystrokes. Mock project (offline web build).
 * Ctrl K searches lines, machines, HMI screens, fault codes, alarm texts, part numbers, open work orders and pages;
 * results show the machine's line; recent items and pinned lines show before typing; the breadcrumb trail ends in the
 * tab you are on; "?" lists the shortcuts and g h / g l / g w jump around.
 */

const LINE = { id: "line-a1", name: "Filler line 1" };
const MACHINE = { id: "mach-press", name: "Cap press" };

const results = (page: Page) => page.getByRole("listbox", { name: "Search results" });
const box = (page: Page) => page.getByRole("combobox", { name: /Search machines/ });

async function search(page: Page, q: string) {
  // The shell's shortcut listener attaches on hydration (the palette itself loads lazily since brief 245): retry the key.
  await expect(async () => {
    if (!(await box(page).isVisible())) await page.keyboard.press("Control+k");
    await expect(box(page)).toBeFocused({ timeout: 1_000 });
  }).toPass({ timeout: 10_000 });
  await box(page).fill(q);
}

test.describe("find anything", () => {
  test("by fault code: the result names the machine and its line", async ({ page }) => {
    await page.goto(`/lines/${LINE.id}`);
    await search(page, "E-415");
    const option = results(page).getByRole("option").filter({ hasText: "E-415" }).filter({ hasText: MACHINE.name }).first();
    await expect(option).toContainText(LINE.name);
    await option.click();
    await expect(page).toHaveURL(new RegExp(`/machines/${MACHINE.id}/troubleshoot`));
  });

  test("by part number, however it is typed", async ({ page }) => {
    await page.goto(`/lines/${LINE.id}`);
    await search(page, "1756 l61");
    const option = results(page).getByRole("option").filter({ hasText: "1756-L61" }).first();
    await expect(option).toBeVisible();
    await expect(results(page).getByText("Parts and catalog numbers")).toBeVisible();
    await expect(option).toContainText(LINE.name);
  });

  test("by machine, Enter opens it", async ({ page }) => {
    await page.goto("/lines");
    await search(page, "cap press");
    await expect(results(page).getByRole("option").first()).toContainText(MACHINE.name);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`/machines/${MACHINE.id}$`));
  });

  test("alarm texts, HMI screens and open work orders are searchable", async ({ page }) => {
    await page.goto(`/lines/${LINE.id}`);
    await search(page, "guard door");
    await expect(results(page).getByText("Alarm texts")).toBeVisible();
    await expect(results(page).getByRole("option").filter({ hasText: "Guard door open" }).first()).toBeVisible();
    await box(page).fill("hmi screen");
    await expect(results(page).getByText("HMI screens").first()).toBeVisible();
    await box(page).fill("link drops");
    await expect(results(page).getByRole("option").filter({ hasText: "Intermittent link drops" }).first()).toBeVisible();
  });

  test("recent items and pinned lines show before typing", async ({ page }) => {
    await page.goto("/lines");
    await search(page, "cap press");
    await expect(results(page).getByRole("option").first()).toContainText(MACHINE.name);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(new RegExp(`/machines/${MACHINE.id}$`));

    await page.keyboard.press("Control+k");
    await expect(results(page).getByText("Recent", { exact: true })).toBeVisible();
    await expect(results(page).getByRole("option").first()).toContainText(MACHINE.name);

    // Pin a line from its result; it leads the empty search from then on, also after a reload.
    await box(page).fill("filler line");
    await page.getByRole("button", { name: `Pin ${LINE.name}` }).click();
    await page.keyboard.press("Escape");
    await page.reload();
    await expect(page.getByRole("navigation", { name: "Breadcrumb" })).toBeVisible();
    await page.keyboard.press("Control+k");
    await expect(results(page).getByText("Pinned lines")).toBeVisible();
    await expect(results(page).getByRole("option").first()).toContainText(LINE.name);
  });

  test("breadcrumbs: Plant, Line, Machine, tab, each clickable, back to my line", async ({ page }) => {
    await page.goto(`/machines/${MACHINE.id}/troubleshoot`);
    const crumbs = page.getByRole("navigation", { name: "Breadcrumb" });
    await expect(crumbs.getByRole("link", { name: "Akron Assembly" })).toBeVisible();
    await expect(crumbs.getByRole("link", { name: LINE.name })).toBeVisible();
    await expect(crumbs.getByRole("link", { name: MACHINE.name })).toBeVisible();
    await expect(crumbs.locator('[aria-current="location"]')).toHaveText("Ask / fault code");
    await crumbs.getByRole("link", { name: MACHINE.name }).click();
    await expect(page).toHaveURL(new RegExp(`/machines/${MACHINE.id}$`));
    await page.getByRole("navigation", { name: "Breadcrumb" }).getByRole("link", { name: "Back to my line" }).click();
    await expect(page).toHaveURL(new RegExp(`/lines/${LINE.id}$`));
  });

  test("a weak match is offered apart, never as the answer (brief 356)", async ({ page }) => {
    await page.goto(`/machines/${MACHINE.id}/troubleshoot`);
    const question = page.getByLabel(/What is happening/);
    await expect(async () => {   // typed before hydration, the value is lost
      await question.fill("something rattling");
      await expect(page.getByRole("button", { name: "Ask", exact: true })).toBeEnabled({ timeout: 1500 });
    }).toPass({ timeout: 15_000 });
    await page.getByRole("button", { name: "Ask", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Not covered by the sources on file" })).toBeVisible();
    const maybe = page.getByRole("region", { name: "Might be this page" });
    await expect(maybe).toContainText("Not an answer");
    await expect(maybe).toContainText("Loose guide rails rattle at high speed");
  });

  test("? lists the shortcuts; g h, g l, g w jump", async ({ page }) => {
    await page.goto(`/lines/${LINE.id}`);
    await expect(page.getByRole("navigation", { name: "Breadcrumb" })).toBeVisible();
    await page.keyboard.press("?");
    const sheet = page.getByRole("dialog", { name: "Keyboard shortcuts" });
    await expect(sheet).toContainText("Ctrl K");
    await expect(sheet).toContainText("g then w");
    await page.keyboard.press("Escape");
    await expect(sheet).toBeHidden();

    await page.keyboard.press("g");
    await page.keyboard.press("w");
    await expect(page).toHaveURL(/\/my-work/);
    await page.keyboard.press("g");
    await page.keyboard.press("l");
    await expect(page).toHaveURL(new RegExp(`/lines/${LINE.id}$`));
    await page.keyboard.press("g");
    await page.keyboard.press("h");
    await expect(page).toHaveURL(/localhost:\d+\/$/);
  });

  test("the sidebar's Go to… hands what it cannot find to the same search", async ({ page }) => {
    await page.goto(`/lines/${LINE.id}`);
    const goTo = page.getByRole("navigation", { name: "Primary" }).getByRole("searchbox", { name: "Go to…" });
    await page.waitForLoadState("networkidle");   // typed before hydration, the value is lost
    await expect(async () => {
      await goTo.fill("E-415");
      await expect(page.getByRole("button", { name: /Search everything for/ })).toBeVisible({ timeout: 1500 });
    }).toPass({ timeout: 15_000 });
    await page.getByRole("button", { name: /Search everything for/ }).click();
    await expect(box(page)).toHaveValue("E-415");
    await expect(results(page).getByRole("option").filter({ hasText: "E-415" }).first()).toBeVisible();
  });
});
