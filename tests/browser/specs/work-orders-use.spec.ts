import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 179: work orders that planners and techs use. Mock project (offline web build, synthetic orders).
 * List/Board toggle, saved views, bulk assign with who and when, create from a stop with the back-link, My work.
 */

const PERSONA_KEY = "cl.persona.v1";

async function as(page: Page, persona: "engineer" | "maintenance") {
  await page.addInitScript(([pk, persona]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona, home_line_id: "line-a1" }));
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [PERSONA_KEY, persona] as const);
}

const rows = (page: Page) => page.getByTestId("order-row");
const view = (page: Page, name: string) => page.getByRole("group", { name: "View" }).getByRole("button", { name });

test.describe("work orders @ 1440", () => {
  test("List is the default; Board shows five status columns; the choice is remembered", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/work-orders");
    await expect(page.getByRole("heading", { level: 1, name: "Work orders" })).toBeVisible();
    await expect(view(page, "List")).toHaveAttribute("aria-pressed", "true");
    await expect(rows(page)).toHaveCount(8);
    await expect(page.getByText("never write to your CMMS", { exact: false })).toBeVisible();

    await view(page, "Board").click();
    const board = page.getByTestId("board");
    await expect(board).toBeVisible();
    for (const col of ["Open", "Assigned", "In progress", "Waiting for parts", "Done"]) {
      await expect(board.getByRole("region", { name: col })).toBeVisible();
    }
    await expect(board.getByTestId("board-card")).toHaveCount(8);

    await page.reload();
    await expect(page.getByTestId("board")).toBeVisible();
    await expect(view(page, "Board")).toHaveAttribute("aria-pressed", "true");
    await view(page, "List").click();
    await expect(rows(page)).toHaveCount(8);
  });

  test("filters show counts and stay; a saved view brings them back", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/work-orders");
    await expect(rows(page)).toHaveCount(8);
    // counts on each filter
    await expect(page.getByRole("combobox", { name: "Assignee" }).getByRole("option", { name: "Unassigned (3)" })).toHaveCount(1);
    await page.getByRole("combobox", { name: "Line" }).selectOption({ label: "Filler line 1 (5)" });
    await page.getByRole("button", { name: /^Overdue/ }).click();
    await expect(rows(page)).toHaveCount(2);
    // they stay after a reload
    await page.reload();
    await expect(rows(page)).toHaveCount(2);
    // save as a named view, clear, apply it again
    await page.getByLabel("Name for this view").fill("Line 1 overdue");
    await page.getByRole("button", { name: "Save view" }).click();
    await page.getByRole("button", { name: "Clear filters" }).click();
    await expect(rows(page)).toHaveCount(8);
    await page.getByRole("group", { name: "Saved views" }).getByRole("button", { name: "Line 1 overdue", exact: true }).click();
    await expect(rows(page)).toHaveCount(2);
    await page.reload();
    await expect(page.getByRole("group", { name: "Saved views" }).getByRole("button", { name: "Line 1 overdue", exact: true })).toBeVisible();
  });

  test("bulk assign: two rows to Maria, with who and when in the history", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/work-orders");
    await page.getByRole("combobox", { name: "Assignee" }).selectOption({ label: "Unassigned (3)" });
    await expect(rows(page)).toHaveCount(3);
    await page.getByRole("checkbox", { name: "Select RL-0003" }).check();
    await page.getByRole("checkbox", { name: "Select RL-0005" }).check();
    await expect(page.getByTestId("selected-count")).toHaveText("2");
    await page.getByRole("combobox", { name: "Assign selected to" }).selectOption({ label: "Maria Gomez" });
    // they are no longer unassigned, so they leave this filtered list
    await expect(rows(page)).toHaveCount(1);
    await page.getByRole("button", { name: "Clear filters" }).click();
    await page.getByRole("combobox", { name: "Assignee" }).selectOption({ label: "Maria Gomez (3)" });
    await expect(rows(page)).toHaveCount(3);
    await expect(rows(page).first()).toContainText("Assigned to Maria Gomez (Open → Assigned) · You");
    await page.getByRole("link", { name: "RL-0003" }).click();
    await expect(page.getByTestId("history-entry").first()).toContainText("Assigned to Maria Gomez (Open → Assigned)");
    await expect(page.getByTestId("history-entry").first()).toContainText("You");
  });

  test("create from a stop: pre-filled, links back, and the list shows where it came from", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/work-orders/new?from=stop&machine=mach-press&stop=inc-42&fault=E-101&minutes=45&cause=Worn%20encoder%20cable&cause_source=Stop%20inc-42%2C%20fix%20note&back=/incidents/inc-42");
    await expect(page.getByLabel("What needs doing?")).toHaveValue("Fault E-101 on Cap press");
    await expect(page.getByLabel("Machine")).toHaveValue("mach-press");
    const carried = page.getByRole("list", { name: "Carried from the problem" }).or(page.locator("dl[aria-label='Carried from the problem']"));
    await expect(carried).toContainText("E-101");
    await expect(carried).toContainText("45 min");
    await expect(carried).toContainText("Worn encoder cable");
    await page.getByRole("button", { name: "Create work order" }).click();
    await expect(page).toHaveURL(/\/work-orders\/[^/]+$/);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("RL-0009");
    await expect(page.getByTestId("source-link")).toHaveAttribute("href", "/incidents/inc-42");
    await expect(page.getByTestId("history-entry").first()).toContainText("Created from Stop on Cap press · E-101");
    await page.goto("/work-orders");
    await expect(rows(page).filter({ hasText: "RL-0009" })).toContainText("From Stop on Cap press · E-101");
  });

  test("act on one order: status, due date and a note each show who and when", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/work-orders");
    await page.getByRole("link", { name: "RL-0003" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toContainText("RL-0003");
    await page.getByRole("combobox", { name: /^Status/ }).selectOption("in_progress");
    await page.getByLabel("Due date").fill("2026-12-30");
    await page.getByLabel("Add a note").fill("Pads ordered");
    await page.getByRole("button", { name: "Add note" }).click();
    const h = page.getByTestId("history-entry");
    await expect(h).toHaveCount(4);
    await expect(h.nth(0)).toContainText("Note: Pads ordered");
    await expect(h.nth(1)).toContainText("Due date set to 2026-12-30");
    await expect(h.nth(2)).toContainText("Status: Open → In progress");
    await expect(h.nth(0)).toContainText("You");
  });

  test("download CSV is the hand-off", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/work-orders");
    const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download CSV" }).click()]);
    expect(dl.suggestedFilename()).toMatch(/^work-orders-\d{4}-\d{2}-\d{2}\.csv$/);
  });

  test("the CMMS import is still reachable", async ({ page }) => {
    await as(page, "engineer");
    await page.goto("/work-orders/import");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.goto("/work-orders");
    await page.getByRole("link", { name: "import your CMMS history" }).click();
    await expect(page).toHaveURL(/\/work-orders\/import$/);
  });
});

test.describe("my work @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("assigned to me: overdue first, then due today, with big targets", async ({ page }) => {
    await as(page, "maintenance");
    await page.goto("/my-work");
    const list = page.getByRole("list", { name: "Work orders assigned to me" });
    const items = list.getByTestId("my-order");
    await expect(items).toHaveCount(2);
    await expect(items.nth(0)).toContainText("RL-0001");
    await expect(items.nth(0)).toContainText("Overdue");
    await expect(items.nth(1)).toContainText("RL-0002");
    await expect(items.nth(1)).toContainText("Due today");
    for (const el of [items.nth(0).getByRole("link"), items.nth(0).getByRole("combobox")]) {
      const box = await el.boundingBox();
      expect(box!.height).toBeGreaterThanOrEqual(44);
    }
    await items.nth(1).getByRole("combobox").selectOption("done");
    await expect(items).toHaveCount(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
});
