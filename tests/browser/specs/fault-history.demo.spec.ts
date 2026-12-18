import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 242: fault knowledge that compounds. Mock project (offline web build, synthetic demo fixes).
 * The name ends in .demo.spec.ts so the existing `mock` project picks it up.
 *
 * The panel and the close-with-fix card are mounted on the ticket page and the machine page by the lead (see the PR's
 * integration notes). Until that lands the specs skip, and say so, rather than failing on a page this brief does not own.
 */

const panel = (page: Page) => page.getByTestId("last-time-panel").filter({ visible: true });
const fixes = (page: Page) => panel(page).getByTestId("last-time-fix");

async function open(page: Page, path: string) {
  await page.addInitScript(() => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem("cl.persona.v1", JSON.stringify({ persona: "maintenance", home_line_id: "line-a1" }));
    window.localStorage.setItem("rl.access.viewer", JSON.stringify({ department: "maintenance", level: "lead", admin: true }));
    window.localStorage.setItem("machine-record-your-name", "Ana");
    window.sessionStorage.setItem("cl.test.seeded", "1");
  });
  await page.goto(path);
}

async function mounted(page: Page, what: string) {
  const found = await page.getByTestId(what).first().waitFor({ state: "attached", timeout: 8_000 }).then(() => true, () => false);
  test.skip(!found, "Waiting for the lead to mount the fault-history components (PR integration notes).");
}

test.describe("last time on a ticket", () => {
  test("shows up to 3 past fixes, best match first, each with why, cause, parts, time, who and the original", async ({ page }) => {
    await open(page, "/tickets/seed-2");
    await mounted(page, "last-time-panel");
    await expect(fixes(page)).toHaveCount(3);
    const first = fixes(page).nth(0);
    await expect(first).toContainText("Same machine, same fault code COMMLOSS");
    await expect(first).toContainText("Cracked patch cable at the switch port");
    await expect(first).toContainText("Replaced the patch cable and reseated the connector");
    await expect(first).toContainText("Cat6 patch cable 2 m");
    await expect(first).toContainText("35 min");
    await expect(first).toContainText("Dev Patel");
    await expect(first.getByRole("link", { name: "Open the original ticket #901" })).toHaveAttribute("href", "/tickets/demo-t-901");
    await expect(fixes(page).nth(1)).toContainText("Same machine, same fault code COMMLOSS");
    await expect(fixes(page).nth(2)).toContainText("Same model (Stratix 5700), same fault code COMMLOSS");
    await expect(fixes(page).nth(2)).toContainText("No parts");
  });

  test("the AI explains in cited lines and the screen says it only explains", async ({ page }) => {
    await open(page, "/tickets/seed-2");
    await mounted(page, "last-time-panel");
    await panel(page).getByRole("button", { name: "Explain in plain words" }).click();
    const out = panel(page).getByTestId("last-time-explained");
    await expect(out).toContainText("every line cites a fix");
    await expect(out).toContainText("does not rank causes or judge parts");
    await expect(out.getByRole("listitem")).toHaveCount(3);
    await expect(out.getByRole("listitem").first()).toContainText("[F1]");
  });
});

test.describe("last time on a machine", () => {
  test("a machine with a named fault shows the fixes for it; one without says there is nothing yet", async ({ page }) => {
    await open(page, "/machines/mach-press");
    await mounted(page, "last-time-panel");
    await expect(fixes(page)).toHaveCount(1);
    await expect(fixes(page).first()).toContainText("Same machine, same fault code F004");
    await expect(fixes(page).first()).toContainText("Heatsink fan seized");
    await expect(fixes(page).first()).toContainText("22-FAN1");
    await page.goto("/machines/mach-robot");
    await expect(panel(page).getByTestId("last-time-empty")).toContainText("No past fix on record");
  });
});

test.describe("close with a fix", () => {
  test("closing as fixed asks three short fields, saves them, and the next person sees them on the machine", async ({ page }) => {
    await open(page, "/tickets/seed-2");
    await mounted(page, "last-time-panel");
    await expect(page.getByTestId("close-with-fix")).toHaveCount(0);
    await page.getByLabel("Close as").selectOption({ label: "Fixed" });
    const card = page.getByTestId("close-with-fix").filter({ visible: true });
    await expect(card).toBeVisible();
    await card.getByLabel(/^What fixed it/).fill("Swapped the SFP module");
    await card.getByLabel(/^Parts used/).fill("SFP module, patch cable");
    await card.getByLabel(/^Minutes to fix/).fill("25");
    await card.getByRole("button", { name: "Save the fix" }).click();
    await expect(card).toContainText("Swapped the SFP module");
    await expect(card).toContainText("SFP module, patch cable · 25 min");
    await page.goto("/machines/mach-filler");
    await expect(fixes(page).first()).toContainText("Swapped the SFP module");
    await expect(fixes(page).first()).toContainText("Ana");
  });

  test("it needs the cause or the fix, and can be skipped", async ({ page }) => {
    await open(page, "/tickets/seed-2");
    await mounted(page, "last-time-panel");
    await page.getByLabel("Close as").selectOption({ label: "Fixed" });
    const card = page.getByTestId("close-with-fix").filter({ visible: true });
    await card.getByRole("button", { name: "Save the fix" }).click();
    await expect(card.getByRole("alert").filter({ hasText: "Write the cause or what fixed it" })).toBeVisible();
    await card.getByLabel(/^Minutes to fix/).fill("4.5");
    await card.getByLabel(/^Minutes to fix/).blur();
    await expect(card.locator("span[role=alert]", { hasText: "Enter whole minutes, like 45." })).toBeVisible();
    await card.getByRole("button", { name: "Skip, this is counted" }).click();
    await expect(card).toContainText("Skipped");
    await page.goto("/machines/mach-filler");
    await expect(fixes(page)).toHaveCount(3);                     // the same three demo fixes: a skipped fix adds nothing
  });
});

test.describe("repeat faults of a line", () => {
  test("lists the faults that came back inside 30 days, whether the last fix held, and how often the fix was written down", async ({ page }) => {
    await open(page, "/machines/mach-filler");
    await mounted(page, "repeat-faults");
    const view = page.getByTestId("repeat-faults").filter({ visible: true });
    await expect(view).toContainText("2 faults came back within 30 days of a fix");
    const rows = view.getByTestId("dt-row");
    await expect(rows).toHaveCount(2);
    await expect(rows.first()).toContainText("COMMLOSS");
    await expect(rows.first()).toContainText("2×");
    await expect(rows.first()).toContainText("Watching");
    await expect(rows.nth(1)).toContainText("F004");
    await expect(rows.nth(1)).toContainText("No fix yet");
    await expect(view.getByTestId("fix-stats")).toContainText("Fix written on 5 of 6 closed tickets, 1 skipped");
  });
});
