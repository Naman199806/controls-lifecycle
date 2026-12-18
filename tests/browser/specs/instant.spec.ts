import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 260: nothing waits on the server before it shows. With an artificially slow API (the offline demo's pause made
 * 1.5 s long through localStorage "racklore.test.api", see lib/api/mock-latency.ts) a change appears at once; when the
 * call is made to fail with a 500 it goes back and says why next to the control. Plant systems are never written to:
 * these are Racklore's own records.
 */
const SLOW_MS = 1_500;
const SHOWS_AT_ONCE_MS = 400;   // far under SLOW_MS: if the screen waited for the server this would fail

async function api(page: Page, t: { delay?: number; fail?: string[] }) {
  await page.addInitScript((v) => window.localStorage.setItem("racklore.test.api", JSON.stringify(v)), t);
}
async function engineer(page: Page) {
  await page.addInitScript(() => window.localStorage.setItem("cl.persona.v1", JSON.stringify({ persona: "engineer", home_line_id: "line-a1" })));
}
const vis = (page: Page, name: string) => page.getByRole("combobox", { name, exact: true }).filter({ visible: true });

test.describe("instant writes", () => {
  test("a ticket status change shows in under 100 ms", async ({ page }) => {
    await engineer(page);
    await page.addInitScript(() => {
      const w = window as unknown as { __t0: number; __t1: number };
      document.addEventListener("change", () => { w.__t0 = performance.now(); w.__t1 = 0; }, true);
      new MutationObserver(() => { if (w.__t0 && !w.__t1 && document.body.textContent?.includes("Closed:")) w.__t1 = performance.now(); })
        .observe(document, { childList: true, subtree: true, characterData: true });
    });
    await page.goto("/tickets/seed-8");
    await vis(page, "Status").selectOption({ label: "Done" });
    await expect(page.getByText(/Closed:/).first()).toBeVisible();
    const ms = await page.evaluate(() => { const w = window as unknown as { __t0: number; __t1: number }; return w.__t1 - w.__t0; });
    expect(ms, `status change took ${Math.round(ms)} ms`).toBeLessThan(100);
  });

  test("PM suggestion: accept leaves the queue at once, and comes back with the reason on a 500", async ({ page }) => {
    await engineer(page);
    await api(page, { delay: SLOW_MS, fail: ["pm.review"] });
    await page.goto("/machines/mach-robot/pm?view=tasks");
    const queue = page.getByRole("heading", { name: /Review queue/ });
    await expect(queue).toBeVisible();
    const card = page.locator("li").filter({ hasText: "AI suggestion" }).filter({ visible: true }).first();
    const title = (await card.getByRole("heading", { level: 3 }).textContent()) ?? "";
    await card.getByRole("button", { name: "Accept task" }).click();
    await expect(page.getByRole("heading", { name: title })).toHaveCount(0, { timeout: SHOWS_AT_ONCE_MS });   // gone before the server answered
    const back = page.getByRole("alert").filter({ hasText: "back in the queue" });
    await expect(back).toContainText("could not save", { timeout: SLOW_MS + 3_000 });
    await expect(page.getByRole("heading", { name: title })).toBeVisible();
  });

  test("PM suggestion: accepted for good when the server agrees", async ({ page }) => {
    await engineer(page);
    await api(page, { delay: SLOW_MS });
    await page.clock.install();                  // the server's delay runs on the page clock: we move it, not wait for it
    await page.goto("/machines/mach-robot/pm?view=tasks");
    const card = page.locator("li").filter({ hasText: "AI suggestion" }).filter({ visible: true }).first();
    const title = (await card.getByRole("heading", { level: 3 }).textContent()) ?? "";
    await card.getByRole("button", { name: "Accept task" }).click();
    await expect(page.getByRole("heading", { name: /Review queue/ })).toHaveCount(0, { timeout: SHOWS_AT_ONCE_MS });
    await expect(page.getByText(title).first()).toBeVisible();
    await page.clock.runFor(SLOW_MS + 500);
    await expect(page.getByText(title).first()).toBeVisible();   // still there after the server answered
  });

  test("alert: I've got it shows at once; a 500 undoes it and says so", async ({ page }) => {
    await api(page, { delay: SLOW_MS, fail: ["alert.ack"] });
    await page.goto("/me/alerts");
    const first = page.getByRole("region", { name: "Alert inbox" }).locator("[aria-label]").filter({ has: page.getByRole("button", { name: "I've got it" }) }).first();
    await expect(first).toBeVisible();
    const card = page.locator(`[aria-label=${JSON.stringify(await first.getAttribute("aria-label"))}]`).first();   // by name: the filter above stops matching once it is acknowledged
    await card.getByRole("button", { name: "I've got it" }).click();
    await expect(card.getByText("Acknowledged", { exact: true })).toBeVisible({ timeout: SHOWS_AT_ONCE_MS });
    await expect(card.getByRole("alert")).toContainText("Nothing was changed", { timeout: SLOW_MS + 3_000 });
    await expect(card.getByText("Acknowledged", { exact: true })).toHaveCount(0);
    await expect(card.getByRole("button", { name: "I've got it" })).toBeVisible();
  });

  test("line book: a saved edit shows at once; a 500 puts the editor back with the words in it", async ({ page }) => {
    await api(page, { delay: SLOW_MS, fail: ["book.save"] });
    await page.goto("/lines/line-a1/book");
    const sec = page.locator('[data-section-type="announcements"]');
    await sec.getByRole("button", { name: "Edit", exact: true }).click();
    await sec.getByRole("textbox", { name: "Edit Announcements" }).fill("Fire drill at 10:00 on Thursday.");
    await sec.getByRole("button", { name: "Save", exact: true }).click();
    await expect(sec).toContainText("Fire drill at 10:00 on Thursday.", { timeout: SHOWS_AT_ONCE_MS });
    await expect(sec.getByRole("button", { name: "Edit", exact: true })).toBeVisible({ timeout: SHOWS_AT_ONCE_MS });
    await expect(sec.getByRole("alert")).toContainText("could not save", { timeout: SLOW_MS + 3_000 });
    await expect(sec.getByRole("textbox", { name: "Edit Announcements" })).toHaveValue("Fire drill at 10:00 on Thursday.");
  });

});
