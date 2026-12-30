/**
 * Brief 288: does this page have help? A light check for the "?" button, so the written help for every page
 * (sources/) loads only when the panel opens. Pages without a one-line purpose that still have written help are
 * listed here; has-help.test.ts proves this agrees with helpFor() for every written page.
 */
import { purposeFor } from "../../components/shell/page-purpose";

/** Written help on routes that have no one-line purpose (each covers its sub-paths, as in pages.ts). */
export const HELP_WITHOUT_PURPOSE = ["/screen", "/onboarding", "/before-visit"];

export function hasHelp(pathname: string | null | undefined): boolean {
  const path = (pathname ?? "").split(/[?#]/)[0].replace(/\/+$/, "") || "/";
  if (path === "/" || purposeFor(path)) return true;
  return HELP_WITHOUT_PURPOSE.some((r) => path === r || path.startsWith(r + "/"));
}
