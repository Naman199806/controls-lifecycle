import { expect, test, type Page } from "@playwright/test";

/**
 * Projects as boards, tables and timelines (brief 201) in mock mode: a planned-shutdown project made from a template, tickets
 * added with "#", cards moved and dragged on the board (a WIP limit is shown in words), a table with inline fields and sums,
 * a timeline with bars, milestone markers and a shaded shutdown window (dates move with the keyboard), a saved view, the
 * project home with status updates, the ticket's side panel naming its project, and the phone at 390 px (board scrolls
 * sideways with snap, table becomes cards, timeline is read-only). Items live in the browser in the demo (like tickets);
 * the API routes are covered by services/api/tests/test_project_board_routes.py and tests/e2e/test_project_board.py.
 */
const GUARD = "/lines/line-a1/projects/prj-guard";
const tab = (page: Page, name: string) => page.getByRole("tab", { name, exact: true });
const column = (page: Page, name: string) => page.getByRole("region", { name: `Column ${name}`, exact: true });

test.describe("project board", () => {
  test("board: cards by status, a WIP limit in words, drag a card, the Move list, saved views", async ({ page }) => {
    await page.goto(GUARD);
    await tab(page, "Board").click();
    await expect(column(page, "To do").getByTestId("board-card")).toHaveCount(2);
    await expect(column(page, "Doing")).toContainText("2 of 2");
    const card = column(page, "To do").getByRole("listitem", { name: /Order spare door switches/ });
    await expect(card).toContainText("Due 2026-12-15");
    await card.dragTo(column(page, "Doing"));
    await expect(column(page, "Doing")).toContainText("3 of 2, over the limit");
    await expect(column(page, "To do").getByTestId("board-card")).toHaveCount(1);

    // the keyboard and touch way: a Move list on every card
    await page.getByLabel("Move Train the shift on the new latch to").selectOption({ label: "Done" });
    await expect(column(page, "Done")).toContainText("Train the shift on the new latch");

    // a ticket on the board shows its number, owner, due date and its own status
    const ticket = column(page, "Doing").getByRole("listitem", { name: /encoder cable/ });
    await expect(ticket).toContainText("#1001");
    await expect(ticket).toContainText("Ticket: To do");

    // filters like the ticket list; a saved, named view
    await page.getByLabel("Filter by status").selectOption("doing");
    await expect(page.getByTestId("board-card")).toHaveCount(3);
    await page.getByLabel("View name").fill("Doing now");
    await page.getByRole("button", { name: "Save as new view" }).click();
    await expect(page.getByRole("button", { name: "Saved view Doing now" })).toHaveAttribute("aria-pressed", "true");
    await tab(page, "Table").click();                 // a different layout keeps the project
    await tab(page, "Board").click();
    await page.getByRole("button", { name: "Saved view Doing now" }).click();
    await expect(page.getByLabel("Filter by status")).toHaveValue("doing");
    await expect(page.getByTestId("board-card")).toHaveCount(3);
  });

  test("a planned shutdown from a template: starter items, tickets by #, table sums, timeline with window and markers, done", async ({ page }) => {
    await page.goto("/lines/line-a1/projects");
    await page.getByLabel("Title", { exact: true }).fill("Annual shutdown 2027");
    await page.getByRole("textbox", { name: "Owner", exact: true }).fill("Erin Walsh");
    await page.getByLabel("Start from").selectOption({ label: "Planned shutdown" });
    await page.getByLabel("Start date").fill("2027-01-11");
    await page.getByLabel("Due date").fill("2027-01-17");
    await expect(page.getByLabel(/Plant-wide/)).toBeChecked();
    await page.getByRole("button", { name: "Create project" }).click();
    const table = page.getByRole("table", { name: "Projects" });
    await expect(table).toContainText("Annual shutdown 2027");
    await expect(table).toContainText("Plant-wide");
    await table.getByRole("link", { name: "Annual shutdown 2027" }).click();

    await tab(page, "Board").click();
    await expect(column(page, "Planned").getByTestId("board-card")).toHaveCount(8);
    await expect(column(page, "In progress").getByTestId("board-card")).toHaveCount(0);

    // + Add item: a title is a draft, # picks a ticket
    await page.getByLabel("Add item", { exact: true }).fill("Book the crane");
    await page.getByRole("button", { name: "Add item", exact: true }).click();
    await expect(column(page, "Planned")).toContainText("Book the crane");
    await page.getByLabel("Add item", { exact: true }).fill("#1007");
    await page.getByRole("list", { name: "Matching tickets" }).getByRole("button", { name: /Case wrapper jam clearing/ }).click();
    await expect(column(page, "Planned")).toContainText("#1007");
    await page.getByLabel("Move Case wrapper jam clearing on infeed to").selectOption({ label: "In progress" });
    await expect(column(page, "In progress")).toContainText("#1007");

    // table: inline fields and sums
    await tab(page, "Table").click();
    await page.getByLabel("Estimate of Book the crane").fill("6");
    await page.getByLabel("Cost of Book the crane").fill("2500");
    await page.getByLabel("Cost of Book the crane").blur();
    await expect(page.getByTestId("table-sums")).toContainText("6 h estimated");
    await expect(page.getByTestId("table-sums")).toContainText("$2,500 cost");
    await page.getByLabel("Group by").selectOption("status");
    await expect(page.getByRole("table", { name: "Project items" })).toContainText("In progress (1)");

    // timeline: bars, milestone markers, the shaded window; a bar moves a day with the arrow keys
    await tab(page, "Timeline").click();
    await expect(page.getByTestId("milestone-marker")).toHaveCount(2);
    await expect(page.getByText("Shaded: Shutdown window")).toBeVisible();
    const bar = page.getByTestId("timeline-bar").filter({ hasText: "" }).first();
    const before = await bar.getAttribute("aria-label");
    await bar.focus();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByTestId("timeline-bar").first()).not.toHaveAttribute("aria-label", before!);
    await expect(page.getByTestId("unscheduled")).toContainText("Book the crane");

    // the ticket's side panel names the project and its status in it
    await page.goto("/tickets/seed-7");
    await expect(page.getByRole("list", { name: "Projects" })).toContainText("Annual shutdown 2027");
    await expect(page.getByRole("list", { name: "Projects" })).toContainText("Status in the project: In progress");
  });

  test("project home: goal, progress, status updates, at-risk flag, then done with the measured result", async ({ page }) => {
    await page.goto(GUARD);
    const home = page.getByRole("region", { name: "Project home" });
    await expect(home).toContainText("1 of 5 done");
    await expect(page.getByTestId("risk-flag")).toContainText("Owner says at risk");
    await expect(page.getByTestId("risk-flag")).toContainText("overdue");
    await page.getByLabel("Update health").selectOption("on_track");
    await page.getByLabel("Update note").fill("Switches arrive Friday");
    await page.getByRole("button", { name: "Post update" }).click();
    await expect(page.getByRole("list", { name: "Owner posts" })).toContainText("Switches arrive Friday");
    await expect(page.getByRole("region", { name: "Status updates" })).toContainText("On track");
    await page.getByLabel("Project goal").fill("Run a full shift without guard trips.");
    await page.getByRole("button", { name: "Save goal" }).click();
    await page.reload();
    await expect(page.getByLabel("Project goal")).toHaveValue("Run a full shift without guard trips.");
    await page.getByRole("button", { name: "Mark done and check the result" }).click();
    await expect(page.getByRole("region", { name: "Result check" }).getByTestId("result-headline")).toHaveText("improved, +3.1 OEE points");
    await expect(page.getByTestId("home-result")).toHaveText("improved, +3.1 OEE points");
    await expect(page.getByTestId("risk-flag")).toHaveCount(0);
  });

  test("the list shows progress, the next milestone and the at-risk flag", async ({ page }) => {
    await page.goto("/lines/line-a1/projects");
    const table = page.getByRole("table", { name: "Projects" });
    await expect(table).toContainText("1 of 5 done");
    await expect(table).toContainText("At risk:");
    await expect(table.getByRole("row", { name: /Servo capper retrofit/ })).toContainText("No items yet");
  });
});

test.describe("project board on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("the board scrolls sideways with snap, the table is cards, the timeline is read-only", async ({ page }) => {
    await page.goto(GUARD);
    await tab(page, "Board").click();
    const board = page.getByLabel("Board", { exact: true });
    await expect(board).toBeVisible();
    expect(await board.evaluate((el) => getComputedStyle(el).scrollSnapType)).toContain("x");
    expect(await board.evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

    await tab(page, "Table").click();
    await expect(page.getByRole("table", { name: "Project items" })).toBeHidden();
    await expect(page.getByRole("list", { name: "Project items" })).toBeVisible();
    await expect(page.getByRole("list", { name: "Project items" }).getByRole("listitem").first()).toBeVisible();

    await tab(page, "Timeline").click();
    await expect(page.getByTestId("timeline-bar").filter({ visible: true })).toHaveCount(0);   // the draggable chart is desktop only
    await expect(page.getByRole("list", { name: "Timeline list" })).toContainText("Machine the fixture");
    await expect(page.getByText("read-only")).toBeVisible();
  });
});
