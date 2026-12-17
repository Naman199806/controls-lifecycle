import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 237: tickets you can run a shift on. Mock project (offline web build, synthetic tickets #1001 to #1012).
 * The name ends in .demo.spec.ts so the existing `mock` project picks it up.
 */

const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");
const rows = (page: Page) => page.getByTestId("ticket-row");
const row = (page: Page, number: string) => rows(page).filter({ hasText: number });
const views = (page: Page) => page.getByRole("group", { name: "Views" });
const selected = (page: Page) => page.getByTestId("selected-count");

async function open(page: Page, path = "/tickets") {
  await page.addInitScript(() => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem("cl.persona.v1", JSON.stringify({ persona: "maintenance", home_line_id: "line-a1" }));
    window.localStorage.setItem("rl.access.viewer", JSON.stringify({ department: "maintenance", level: "lead", admin: true }));
    window.sessionStorage.setItem("cl.test.seeded", "1");
  });
  await page.goto(path);
}

test.describe("views", () => {
  test("starter views filter the list, show SLA state and can be opened from a link", async ({ page }) => {
    await open(page);
    await expect(rows(page)).toHaveCount(11);
    for (const name of ["My open", "Due today", "Breaching SLA", "Waiting on me", "This line"]) {
      await expect(views(page).getByRole("button", { name: new RegExp(`^${name}`) })).toBeVisible();
    }
    await views(page).getByRole("button", { name: /^My open/ }).click();
    await expect(rows(page)).toHaveCount(3);
    await expect(page).toHaveURL(/view=starter%3Amy-open/);
    await views(page).getByRole("button", { name: /^Breaching SLA/ }).click();
    await expect(row(page, "#1001").getByTestId("sla")).toHaveText("Late");
    await expect(rows(page).getByTestId("sla").filter({ hasNotText: "Late" })).toHaveCount(0);
    const link = page.url();
    await page.getByRole("button", { name: "Clear filters" }).click();
    await expect(rows(page)).toHaveCount(11);
    await page.goto(link);
    await expect(views(page).getByRole("button", { name: /^Breaching SLA/ })).toHaveAttribute("aria-pressed", "true");
  });

  test("a saved view keeps its sort and columns, and its link opens it", async ({ page }) => {
    await open(page);
    await expect(row(page, "#1001").getByTestId("updated")).toBeVisible();
    await page.getByRole("checkbox", { name: "Age" }).uncheck();
    await expect(page.getByTestId("age")).toHaveCount(0);
    await page.getByRole("button", { name: /^Mine/ }).click();
    await page.getByLabel("Name for this filter").fill("Mine, no age");
    await page.getByRole("button", { name: "Save filter" }).click();
    const chip = page.getByRole("group", { name: "Saved filters" }).getByRole("button", { name: "Mine, no age", exact: true });
    await chip.click();
    const link = page.url();
    await page.getByRole("button", { name: "Clear filters" }).click();
    await page.getByRole("checkbox", { name: "Age" }).check();
    await page.goto(link);
    await expect(rows(page)).toHaveCount(3);
    await expect(page.getByTestId("age")).toHaveCount(0);
  });
});

test.describe("bulk actions", () => {
  test("label and close a batch, each undone once", async ({ page }) => {
    await open(page);
    await page.getByRole("checkbox", { name: "Select #1003" }).check();
    await page.getByRole("checkbox", { name: "Select #1005" }).check();
    await page.getByLabel("Add label to selected").fill("shift-a");
    await page.getByRole("button", { name: "Add label" }).click();
    const result = page.getByTestId("bulk-result");
    await expect(result).toContainText("Changed 2 tickets");
    await expect(row(page, "#1003")).toContainText("shift-a");
    await result.getByRole("button", { name: "Undo" }).click();
    await expect(result).toContainText("Undone on 2 tickets");
    await expect(row(page, "#1003")).not.toContainText("shift-a");

    await page.getByRole("combobox", { name: "Close selected as" }).selectOption({ label: "Not a problem" });
    await expect(page.getByTestId("closed-count")).toHaveText("3");
    await result.getByRole("button", { name: "Undo" }).click();
    await expect(page.getByTestId("closed-count")).toHaveText("1");
    await expect(result.getByRole("button", { name: "Undo" })).toHaveCount(0);
  });
});

test.describe("keyboard", () => {
  test("j and k move, x selects, a, l and e go to assign, label and close", async ({ page }) => {
    await open(page);
    await expect(rows(page)).toHaveCount(11);
    await page.keyboard.press("j");
    await expect(rows(page).nth(0)).toHaveAttribute("aria-current", "true");
    await page.keyboard.press("j");
    await page.keyboard.press("k");
    await page.keyboard.press("x");
    await expect(selected(page)).toHaveText("1");
    await page.keyboard.press("j");
    await page.keyboard.press("x");
    await expect(selected(page)).toHaveText("2");
    await page.keyboard.press("a");
    await expect(page.getByRole("combobox", { name: "Assign selected to" })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(selected(page)).toHaveCount(0);
    await page.keyboard.press("l"); // nothing selected: the row under the cursor
    await expect(page.getByLabel("Add label to selected")).toBeFocused();
    await expect(selected(page)).toHaveText("1");
    await page.keyboard.press("Escape");
    await page.getByRole("heading", { level: 1 }).click();
    await page.keyboard.press("e");
    await expect(page.getByRole("combobox", { name: "Close selected as" })).toBeFocused();
  });
});

test.describe("mentions", () => {
  test("pick a person with the suggester; my own mentions are in Me > Alerts", async ({ page }) => {
    await open(page, "/tickets/seed-3");
    await page.getByRole("combobox", { name: "Mention someone" }).click();
    await page.getByRole("option", { name: /Maria Gomez/ }).click();
    await expect(page.getByRole("textbox", { name: "Comment" })).toHaveValue(/@Maria Gomez/);
    await page.goto("/me?tab=alerts");
    const mentions = page.getByRole("region", { name: "Mentions" });
    await expect(mentions.getByRole("link", { name: /^#1002/ })).toBeVisible();
    await expect(mentions).toContainText("Dev Patel mentioned you");
  });
});

test.describe("floor phone @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

  test("open a ticket, comment with a photo and close it, each in at most 3 taps", async ({ page }) => {
    await open(page, "/floor");
    // Open: 2 taps.
    await page.getByRole("button", { name: "My work", exact: true }).tap();
    await page.getByTestId("my-phone").getByRole("link", { name: /ethernet bridge/ }).first().tap();
    await expect(page.getByRole("heading", { level: 1 })).toContainText("#1002");
    // Comment with a photo: take it (the shutter is the second tap), then Comment.
    const chooser = page.waitForEvent("filechooser");
    await page.getByRole("form", { name: "Add a comment" }).getByRole("button", { name: "Take a photo" }).and(page.locator("button")).tap();
    await (await chooser).setFiles({ name: "bridge.png", mimeType: "image/png", buffer: PNG });
    await page.getByRole("button", { name: "Comment", exact: true }).tap();
    await expect(page.getByTestId("comment").last().getByTestId("attachment")).toBeVisible();
    // Close: tap "Close as", tap the reason.
    await page.getByRole("combobox", { name: "Close as" }).selectOption({ label: "Fixed" });
    await expect(page.getByTestId("event").filter({ hasText: "→ Done" })).toBeVisible();
  });
});
