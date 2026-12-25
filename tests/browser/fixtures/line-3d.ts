import { expect, type Page } from "@playwright/test";
import { existsSync } from "node:fs";
import path from "node:path";

/**
 * Brief 315: the 3D line view is brief 312 (PR 371). Its checks skip while the route is not in this tree and run by
 * themselves once it is, so merging 312 turns them on without an edit.
 */
export const HAS_3D = existsSync(path.resolve(__dirname, "../../../apps/web/app/lines/[id]/3d/page.tsx"));
export const NO_3D = "the 3D line view (brief 312, PR 371) is not merged yet";

/** CI draws WebGL in software, which the page rightly calls weak: answer as a capable device. */
export const capable = (page: Page) => page.addInitScript(() => {
  Object.defineProperty(navigator, "hardwareConcurrency", { get: () => 8 });
  Object.defineProperty(navigator, "deviceMemory", { get: () => 8 });
  const real = HTMLCanvasElement.prototype.getContext as (this: HTMLCanvasElement, ...a: unknown[]) => unknown;
  HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, kind: string, attributes?: Record<string, unknown>) {
    return real.call(this, kind, attributes && { ...attributes, failIfMajorPerformanceCaveat: false });
  } as typeof HTMLCanvasElement.prototype.getContext;
});

/** CI draws WebGL in software, which the page rightly calls slow: ask for 3D anyway, as a person could. */
export async function open3d(page: Page, url: string): Promise<void> {
  await page.goto(url);
  const anyway = page.getByRole("button", { name: "Show 3D anyway" });
  const view = page.locator("[data-line-3d]");
  await expect(anyway.or(view)).toBeVisible();
  if (await anyway.isVisible()) await anyway.click();
  await expect(view).toHaveAttribute("data-draw-ms", /\d+/, { timeout: 20_000 });
}
