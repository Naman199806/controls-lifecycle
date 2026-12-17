import { expect, type Locator, type Page } from "@playwright/test";

/**
 * Ctrl+K opens search everywhere. The shell attaches its shortcut on hydration and the palette loads on first use
 * (brief 245), so a key pressed right after `goto` can land before either: press until the box has focus.
 */
export async function openSearch(page: Page): Promise<Locator> {
  const box = page.getByRole("combobox", { name: /Search machines/ });
  await expect(async () => {
    if (!(await box.isVisible())) await page.keyboard.press("Control+k");
    await expect(box).toBeFocused({ timeout: 1_000 });
  }).toPass({ timeout: 10_000 });
  return box;
}
