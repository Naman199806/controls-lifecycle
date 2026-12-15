import { expect, test, type Page } from "@playwright/test";

/**
 * The line book (brief 202) in mock mode: a plant list with search, a General section that saves at once and can be put back,
 * a setpoint change that waits for every required team (Controls, Production and Quality, brief 200's teams), is published with
 * a version bump and asks the teams to acknowledge, a rejection with a reason, and the 390px phone.
 * The demo has no sign-in, so "Demo: act as" stands in for each team's person. The real rules run in packages/store (tests/e2e/test_line_book.py).
 */
async function actAs(page: Page, name: string) {
  await page.getByLabel("Act as").first().selectOption({ label: name });
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => { try { if (!window.sessionStorage.getItem("lb-reset")) { window.localStorage.removeItem("racklore.book.v1"); window.localStorage.removeItem("racklore.book.actor.v1"); window.sessionStorage.setItem("lb-reset", "1"); } } catch { /* ignore */ } });
});

test.describe("line book", () => {
  test("home: pages, search by words inside sections, waiting for you", async ({ page }) => {
    await page.goto("/book");
    await expect(page.getByRole("heading", { name: "Line book", level: 1 })).toBeVisible();
    await expect(page.getByTestId("page-row").filter({ hasText: "Night shift handbook" })).toBeVisible();
    await page.getByLabel("Search the line book").fill("lock out");
    await expect(page.getByTestId("search-results")).toContainText("Safety rules and LOTO points");
    await page.getByLabel("Search the line book").fill("whiteboard");
    await expect(page.getByTestId("search-results")).toContainText("Night shift handbook");
    await expect(page.getByTestId("waiting-count")).toHaveText("1");
    await page.getByRole("link", { name: /^Approvals/ }).click();
    await expect(page.getByTestId("waiting-for-you")).toContainText("Waiting for Controls, Production");
  });

  test("a General section saves at once, shows in history and can be put back", async ({ page }) => {
    await page.goto("/lines/line-a1/book");
    const sec = page.locator('[data-section-type="announcements"]');
    await expect(sec).toContainText("General");
    await sec.getByRole("button", { name: "Edit", exact: true }).click();
    await sec.getByRole("textbox", { name: "Edit Announcements" }).fill("Fire drill at 10:00 on Thursday.");
    await sec.getByRole("button", { name: "Save", exact: true }).click();
    await expect(sec).toContainText("Fire drill at 10:00 on Thursday.");
    await expect(sec).toContainText("Version 2");
    await sec.getByRole("button", { name: "History" }).click();
    await sec.getByRole("button", { name: "Revert to this" }).click();
    await expect(sec).toContainText("Changeover to the 500 ml bottle");
    await expect(sec).toContainText("Version 3");
  });

  test("a Controlled setpoint change: diff, every team approves, published with a new version, people acknowledge", async ({ page }) => {
    await page.goto("/lines/line-a1/book");
    const sec = page.locator('[data-section-type="settings"]');
    await expect(sec).toContainText("Controlled");
    await expect(sec.getByRole("button", { name: "Edit", exact: true })).toHaveCount(0);
    await sec.getByRole("button", { name: "Propose a change" }).click();
    const form = page.getByRole("form", { name: "Propose a change" });
    await form.getByRole("textbox", { name: "Value, row 2" }).fill("13");
    await expect(form.getByTestId("diff-table")).toContainText("12");
    await expect(form.getByTestId("diff-table").locator('[data-changed="true"]')).toHaveCount(1);
    await form.getByLabel("Reason").fill("Closure supplier changed; torque window moved up");
    await form.getByRole("button", { name: "Send for approval" }).click();

    await expect(page.getByTestId("change-page")).toBeVisible();
    await expect(page.getByTestId("teams").getByTestId("team-state")).toHaveCount(3);
    // The requester cannot decide their own change.
    await expect(page.getByTestId("teams")).toContainText("You asked for this change");
    // Controls (the demo person is on it) cannot approve what they asked for; Controls person Dev can.
    await actAs(page, "Dev Patel");
    await page.getByTestId("team-state").filter({ hasText: "Controls" }).getByRole("button", { name: "Approve for Controls" }).click();
    await expect(page.getByTestId("team-state").filter({ hasText: "Controls" })).toContainText("Approved");
    await actAs(page, "Lena Fischer");
    await page.getByRole("button", { name: "Approve for Quality" }).click();
    await expect(page.getByTestId("team-state").filter({ hasText: "Quality" })).toContainText("Approved");
    await actAs(page, "Tom Hughes");
    await page.getByRole("button", { name: "Approve for Production" }).click();
    await expect(page.getByTestId("event").filter({ hasText: "Published as version 2" })).toBeVisible();

    // The page now shows the new value and a notice asks people to read and understand it.
    await page.goto("/lines/line-a1/book");
    await expect(page.locator('[data-section-type="settings"]')).toContainText("Version 2");
    await expect(page.getByTestId("unacked-banner")).toContainText("haven't acknowledged");
    await actAs(page, "Dev Patel");
    await page.getByTestId("ack").first().getByRole("button", { name: "Read and understood" }).click();
  });

  test("the seeded request: Controls approves, then Production rejects with a reason and nothing is published", async ({ page }) => {
    await page.goto("/book?tab=approvals");
    await page.getByTestId("waiting-for-you").getByRole("link", { name: /^LB-/ }).click();
    await expect(page.getByTestId("diff-table")).toContainText("505");
    await actAs(page, "Tom Hughes");
    // Wait for the switch to Production's lead to show, then reject from Production's own row.
    await expect(page.getByRole("button", { name: "Approve for Production" })).toBeVisible();
    await page.getByRole("listitem").filter({ has: page.getByRole("button", { name: "Approve for Production" }) })
      .getByRole("button", { name: "Reject", exact: true }).click();
    const reject = page.getByRole("form", { name: "Reject with a reason" });
    await expect(reject).toContainText("Why does Production reject it?");
    await expect(reject.getByRole("button", { name: "Reject", exact: true })).toBeDisabled();
    await reject.getByLabel("Reason").fill("Fill volume change needs a trial run first");
    await reject.getByRole("button", { name: "Reject", exact: true }).click();
    await expect(page.getByText(/Rejected: Fill volume change needs a trial run first/)).toBeVisible();
    await page.getByRole("textbox", { name: "Comment" }).fill("Let's trial it on Tuesday");
    await page.getByRole("button", { name: "Comment", exact: true }).click();
    await expect(page.getByTestId("comment")).toContainText("Let's trial it on Tuesday");
  });

  test("an admin can see the matrix; Controlled to General asks for approval", async ({ page }) => {
    await page.goto("/book?tab=settings");
    const matrix = page.getByRole("table", { name: "Approval matrix" });
    await expect(matrix).toContainText("Machine settings and setpoints");
    await matrix.locator('[data-type="how_to"]').getByRole("button", { name: "Make Controlled" }).click();
    await expect(matrix.locator('[data-type="how_to"]')).toContainText("Controlled");
    await matrix.locator('[data-type="recipe"]').getByRole("button", { name: /Make General/ }).click();
    await page.getByLabel("Reason to make it General").fill("Recipes are now on the MES");
    await page.getByRole("button", { name: "Ask for approval" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Sent for approval as LB-" })).toBeVisible();
    await expect(matrix.locator('[data-type="recipe"]')).toContainText("Controlled");
  });

  test("on a phone: read, and approve or reject with a reason", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/book?tab=approvals");
    await page.getByTestId("waiting-for-you").getByRole("link", { name: /^LB-/ }).click();
    const scrolls = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    expect(scrolls).toBe(false);
    await page.getByRole("button", { name: "Approve for Controls" }).click();
    await expect(page.getByTestId("team-state").filter({ hasText: "Controls" })).toContainText("Approved");
    await page.goto("/lines/line-a1/book");
    expect(await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)).toBe(false);
  });

  test("key facts on the line home and the sidebar entry", async ({ page }) => {
    await page.goto("/lines/line-a1");
    await expect(page.getByTestId("key-facts").first()).toContainText("Shift contacts");
    await page.getByRole("link", { name: "Open the line book" }).click();
    await expect(page).toHaveURL(/\/lines\/line-a1\/book/);
    await expect(page.getByRole("navigation").getByRole("link", { name: "Line book" }).first()).toBeVisible();
  });
});
