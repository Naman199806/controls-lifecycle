import { expect, type Page } from "@playwright/test";

/**
 * Condition-based replacements for fixed pauses (brief 269). No `waitForTimeout` in specs: wait for the thing you need.
 */

/** Two animation frames: layout and paint have caught up with the last resize / move. For screenshots only. */
export async function paint(page: Page): Promise<void> {
  await page.evaluate(() => new Promise<void>((done) => requestAnimationFrame(() => requestAnimationFrame(() => done()))));
}

/** The form draft (apps/web use-draft.ts) is written to localStorage after a short debounce: wait until it is there. */
export async function draftSaved(page: Page): Promise<void> {
  await expect
    .poll(() => page.evaluate(() => Object.keys(window.localStorage).some((k) => k.startsWith("racklore:draft:"))))
    .toBe(true);
}

/** Everything the page asked for has been answered (used where a spec asserts that nothing was sent). */
export async function quiet(page: Page): Promise<void> {
  await page.waitForLoadState("networkidle");
}
