import { expect, test, type Page } from "@playwright/test";
import { openSearch } from "./open-search";

/**
 * Brief 255: do things from Ctrl K. On a machine page its actions lead in a "Here" group; typing
 * `ticket <words>` fills the title; "?" lists the shortcuts. Mock project (offline web build). Desktop and phone (390).
 */
const MACHINE = { id: "mach-press", name: "Cap press" };
const results = (page: Page) => page.getByRole("listbox", { name: "Search results" });

for (const [name, size] of [["desktop", { width: 1280, height: 800 }], ["phone 390", { width: 390, height: 844 }]] as const) {
  test.describe(name, () => {
    test.use({ viewport: size });

    test("create a ticket from Ctrl+K on a machine page", async ({ page }) => {
      await page.goto(`/machines/${MACHINE.id}`);
      const box = await openSearch(page);
      // Nothing typed: this machine's actions come first, under "Here".
      await expect(results(page).getByText("Here", { exact: true })).toBeVisible();
      await expect(results(page).getByRole("option").first()).toContainText("New ticket");
      await box.fill("ticket belt slipping");
      const option = results(page).getByRole("option").first();
      await expect(option).toContainText("New ticket: belt slipping");
      await page.keyboard.press("Enter");
      await expect(page).toHaveURL(new RegExp(`/tickets/new\\?.*machine=${MACHINE.id}`));
      await expect(page.getByLabel("Title (required)")).toHaveValue("belt slipping");
      await page.getByRole("button", { name: "Create ticket" }).click();
      await expect(page.getByText(/belt slipping/).first()).toBeVisible();
    });

    test("? lists the shortcuts", async ({ page }) => {
      await page.goto("/");
      const box = await openSearch(page);
      await box.fill("?");
      await expect(results(page).getByText("Shortcuts", { exact: true })).toBeVisible();
      await expect(results(page).getByText("New ticket")).toBeVisible();
    });
  });
}

test("assign to me appears only on a ticket page", async ({ page }) => {
  await page.goto("/");
  const box = await openSearch(page);
  await box.fill("assign");
  await expect(results(page).getByRole("option", { name: /Assign to me/ })).toHaveCount(0);
});
