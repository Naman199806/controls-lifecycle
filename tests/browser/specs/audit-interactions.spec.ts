import { expect, test } from "@playwright/test";
import { format } from "../audit/crawl";
import { DESTRUCTIVE, auditPage } from "../audit/interact";
import { seedUrls } from "../audit/routes";

/**
 * Brief 112 interaction audit, one test per route so they shard across workers: click every enabled
 * button, tab and menu item that does not delete or send, open and close every dialog, change every
 * select, submit every form empty and filled. Fails on errors, dead buttons, stuck dialogs and lost focus.
 */
test("destructive filter keeps clicks safe", () => {
  for (const name of ["Delete revision", "Send invite", "Remove", "Sign out", "Reject", "Revoke key"]) expect(name).toMatch(DESTRUCTIVE);
  for (const name of ["Open incident", "Filter", "More", "Add task", "Close", "Show all kinds"]) expect(name).not.toMatch(DESTRUCTIVE);
});

// /design is the design-system specimen page: its buttons are inert samples on purpose.
for (const url of seedUrls().filter((u) => u !== "/design")) {
  test(`interactions on ${url}`, async ({ page }) => {
    test.setTimeout(120_000);
    const findings = await auditPage(page, url);
    expect(findings, format(findings)).toEqual([]);
  });
}
