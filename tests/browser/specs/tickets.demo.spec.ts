import { expect, test, type Locator, type Page } from "@playwright/test";

/**
 * Brief 195: tickets everyone can see. Mock project (offline web build, synthetic tickets #1001 to #1012).
 * The name ends in .demo.spec.ts so the existing `mock` project picks it up.
 * Seed: 11 open + 1 closed. The offline demo user is a tenant owner, so an admin: restricted tickets of others show, labelled.
 * Who may NOT see a restricted ticket is covered by unit tests (canSee, openTicketsAt).
 */

const PERSONA_KEY = "cl.persona.v1";
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");

async function as(page: Page, persona: "engineer" | "maintenance" = "engineer") {
  await page.addInitScript(([pk, persona]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona, home_line_id: "line-a1" }));
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [PERSONA_KEY, persona] as const);
}

const vis = (l: Locator) => l.filter({ visible: true });
const rows = (page: Page) => page.getByTestId("ticket-row");
const tab = (page: Page, name: "Open" | "Closed") => page.getByRole("tab", { name: new RegExp(`^${name}`) });
const heading = (page: Page) => vis(page.getByRole("heading", { level: 1 }));

async function openTicket(page: Page, number: string) {
  await page.getByRole("link", { name: new RegExp(`^${number} `) }).first().click();
  await expect(heading(page)).toContainText(number);
}

test.describe("tickets list @ 1440", () => {
  test("everyone sees the plant's tickets; Open and Closed show counts; restricted ones are labelled", async ({ page }) => {
    await as(page);
    await page.goto("/tickets");
    await expect(heading(page)).toHaveText("Tickets");
    await expect(page.getByTestId("open-count")).toHaveText("11");
    await expect(page.getByTestId("closed-count")).toHaveText("1");
    await expect(rows(page)).toHaveCount(11);
    // A row: number, title, kind, status, owner and assignee avatars, comments, files.
    const row = rows(page).filter({ hasText: "#1002" });
    await expect(row).toContainText("Filler ethernet bridge drops link on night shift");
    await expect(row).toContainText("Work order");
    await expect(row).toContainText("In progress");
    await expect(row.getByLabel("Owner: Dev Patel")).toBeVisible();
    await expect(row.getByLabel("Assignee: You")).toBeVisible();
    await expect(row.getByLabel("2 comments")).toBeVisible();
    await expect(row.getByLabel("2 files")).toBeVisible();
    // Restricted tickets carry a label (an admin sees them; other people do not: see the unit tests).
    await expect(rows(page).filter({ hasText: "#1011" })).toContainText("Restricted");
    await expect(rows(page).filter({ hasText: "#1012" })).toContainText("Restricted");
    await page.getByLabel("Search tickets").fill("#1099");
    await expect(page.getByText("Nothing matches these filters")).toBeVisible();
    await tab(page, "Closed").click();
    await page.getByLabel("Search tickets").fill("");
    await expect(rows(page)).toHaveCount(1);
    await expect(rows(page).first()).toContainText("#1006");
  });

  test("filters show counts and stay; mine, following and overdue; saved filters come back", async ({ page }) => {
    await as(page);
    await page.goto("/tickets");
    await expect(rows(page)).toHaveCount(11);
    await expect(page.getByRole("combobox", { name: "Kind" }).getByRole("option", { name: "Quality hold (1)" })).toHaveCount(1);
    await page.getByRole("combobox", { name: "Kind" }).selectOption({ label: "Quality hold (1)" });
    await expect(rows(page)).toHaveCount(1);
    await expect(rows(page).first()).toContainText("#1009");
    await page.getByRole("button", { name: "Clear filters" }).click();
    await page.getByRole("button", { name: /^Overdue/ }).click();
    await expect(rows(page)).toHaveCount(3);
    await page.getByRole("button", { name: /^Mine/ }).click();
    await expect(rows(page)).toHaveCount(1);
    await expect(rows(page).first()).toContainText("#1001");
    // they stay after a reload
    await page.reload();
    await expect(rows(page)).toHaveCount(1);
    await page.getByLabel("Name for this filter").fill("My overdue");
    await page.getByRole("button", { name: "Save filter" }).click();
    await page.getByRole("button", { name: "Clear filters" }).click();
    await expect(rows(page)).toHaveCount(11);
    await page.getByRole("group", { name: "Saved filters" }).getByRole("button", { name: "My overdue", exact: true }).click();
    await expect(rows(page)).toHaveCount(1);
    await page.getByRole("button", { name: "Clear filters" }).click();
    await page.getByRole("button", { name: /^Following/ }).click();
    await expect(rows(page).filter({ hasText: "#1002" })).toHaveCount(1);
  });

  test("search by number and by words; sort changes the order", async ({ page }) => {
    await as(page);
    await page.goto("/tickets");
    await page.getByLabel("Search tickets").fill("1004");
    await expect(rows(page)).toHaveCount(1);
    await page.getByLabel("Search tickets").fill("gripper");
    await expect(rows(page)).toHaveCount(1);
    await expect(rows(page).first()).toContainText("#1003");
    await page.getByLabel("Search tickets").fill("");
    await page.getByLabel("Sort").selectOption("newest");
    await expect(rows(page).first()).toContainText("#1012");
    await page.getByLabel("Sort").selectOption("oldest");
    await expect(rows(page).first()).toContainText("#1001");
  });

  test("bulk: assign two tickets to Maria; a ticket that cannot take the change is left as it was, with a reason", async ({ page }) => {
    await as(page);
    await page.goto("/tickets");
    await page.getByRole("combobox", { name: "Assignee" }).selectOption({ label: "No assignee (5)" });
    await expect(rows(page)).toHaveCount(5);
    await page.getByRole("checkbox", { name: "Select #1003" }).check();
    await page.getByRole("checkbox", { name: "Select #1005" }).check();
    await expect(page.getByTestId("selected-count")).toHaveText("2");
    await page.getByRole("combobox", { name: "Assign selected to" }).selectOption({ label: "Maria Gomez" });
    await expect(rows(page)).toHaveCount(3); // they leave the "no assignee" list
    await page.getByRole("button", { name: "Clear filters" }).click();
    await page.getByRole("checkbox", { name: "Select #1003" }).check();
    await page.getByRole("combobox", { name: "Set status of selected" }).selectOption({ label: "Waiting" });
    await expect(page.getByRole("status").filter({ hasText: "left as they were" })).toContainText("Say what it is waiting for");
    await openTicket(page, "#1003");
    await expect(page.getByTestId("event").filter({ hasText: "Assigned to Maria Gomez (New → To do)" })).toContainText("You");
  });

  test("keyboard: / jumps to search, Escape clears a selection, rows are links and boxes you can tab to", async ({ page }) => {
    await as(page);
    await page.goto("/tickets");
    await expect(rows(page)).toHaveCount(11);
    await page.keyboard.press("/");
    await expect(page.getByLabel("Search tickets")).toBeFocused();
    await page.keyboard.type("/1");   // typing a slash in the box is not hijacked
    await expect(page.getByLabel("Search tickets")).toHaveValue("/1");
    await page.getByLabel("Search tickets").fill("");
    const box = page.getByRole("checkbox", { name: "Select #1001" });
    await box.focus();
    await page.keyboard.press("Space");
    await expect(page.getByTestId("selected-count")).toHaveText("1");
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("selected-count")).toHaveCount(0);
  });
});

test.describe("ticket page @ 1440", () => {
  test("header, timeline in time order, side panel with owner, assignees, links and labels", async ({ page }) => {
    await as(page);
    await page.goto("/tickets/seed-2");
    await expect(heading(page)).toContainText("#1002");
    await expect(heading(page)).toContainText("Filler ethernet bridge drops link on night shift");
    await expect(page.getByRole("navigation", { name: "Breadcrumb" })).toContainText("Filler line 1");
    await expect(page.getByRole("navigation", { name: "Breadcrumb" })).toContainText("Filler PLC cell");
    await expect(page.getByText("Owner Dev Patel")).toBeVisible();
    const tl = page.getByRole("list", { name: "Timeline" });
    await expect(tl.getByTestId("description")).toContainText("The bridge loses link");
    const order = await tl.locator("> li").allInnerTexts();
    expect(order[0]).toContain("opened this");
    expect(order[1]).toContain("Created");
    expect(order.at(-1)).toContain("To do → In progress");
    // formatting: bold, list items, @mention
    await expect(tl.locator("strong", { hasText: "screen" })).toBeVisible();
    await expect(tl.getByTestId("description").getByRole("listitem")).toHaveText(["Seen on 3 of the last 5 nights", "Link light goes amber first"]);
    // side panel
    const side = page.getByRole("complementary", { name: "Ticket details" });
    await expect(side.getByLabel("Owner", { exact: true })).toHaveValue("u-dev");
    await expect(side.getByRole("list", { name: "Assignees" })).toContainText("Dev Patel");
    await expect(side.getByRole("list", { name: "Assignees" })).toContainText("You");
    await expect(side.getByRole("list", { name: "Labels" })).toContainText("safety");
    await expect(side.getByRole("list", { name: "Linked" })).toContainText("Caused by");
    await expect(side.getByLabel("Parts note")).toBeVisible();
    await expect(side.getByRole("combobox", { name: "Add to project" })).toBeVisible();
    await expect(side.getByText(/brief \d/i)).toHaveCount(0);
  });

  test("comments: formatting, @mention, #ticket link, edit shows edited, delete inside 15 minutes", async ({ page }) => {
    await as(page);
    await page.goto("/tickets/seed-3");
    const composer = page.getByRole("form", { name: "Add a comment" });
    await composer.getByLabel("Comment", { exact: true }).fill("**Checked** the pads\n\n- left pad worn\n- right pad ok\n\nAsk @Maria Gomez, same as #1004. <b>not bold</b>");
    await composer.getByRole("button", { name: "Comment" }).click();
    await expect(page.getByTestId("comment").filter({ hasText: "Checked the pads" })).toBeVisible();
    const mine = page.getByTestId("comment").last();
    await expect(mine.locator("strong")).toHaveText("Checked");
    await expect(mine.getByRole("listitem")).toHaveCount(2);
    await expect(mine.getByText("@Maria Gomez")).toBeVisible();
    await expect(mine.getByRole("link", { name: "#1004" })).toHaveAttribute("href", "/tickets/seed-4");
    await expect(mine).toContainText("<b>not bold</b>"); // text, never markup
    // edit
    await mine.getByRole("button", { name: "Edit" }).click();
    await mine.getByLabel("Edit comment").fill("Checked the pads: left one is worn");
    await mine.getByRole("button", { name: "Save" }).click();
    await expect(page.getByTestId("comment").filter({ hasText: "left one is worn" }).getByTestId("edited")).toHaveText("edited");
    // the commenter and the mentioned person follow
    await expect(page.getByText(/\d+ following/)).toBeVisible();
    // delete inside the window removes it
    await page.getByTestId("comment").filter({ hasText: "left one is worn" }).getByRole("button", { name: "Delete" }).click();
    await expect(page.getByTestId("comment").filter({ hasText: "left one is worn" })).toHaveCount(0);
  });

  test("a comment older than 15 minutes is struck through, not deleted, and keeps its text", async ({ page }) => {
    await as(page);
    await page.goto("/tickets");
    // Age my comment: write one, then move its time back in storage.
    await page.goto("/tickets/seed-5");
    await page.getByRole("form", { name: "Add a comment" }).getByLabel("Comment", { exact: true }).fill("Oil on the filter housing");
    await page.getByRole("form", { name: "Add a comment" }).getByRole("button", { name: "Comment" }).click();
    await expect(page.getByTestId("comment").filter({ hasText: "Oil on the filter housing" })).toBeVisible();
    await page.evaluate(() => {
      const list = JSON.parse(window.localStorage.getItem("racklore.tickets.v1")!);
      for (const t of list) for (const a of t.activity) if (a.note === "Oil on the filter housing") a.at = new Date(Date.now() - 40 * 60000).toISOString();
      window.localStorage.setItem("racklore.tickets.v1", JSON.stringify(list));
      window.dispatchEvent(new StorageEvent("storage", { key: "racklore.tickets.v1" }));
    });
    const c = page.getByTestId("comment").filter({ hasText: "Oil on the filter housing" });
    await expect(c.getByRole("button", { name: "Delete" })).toHaveCount(0);
    await c.getByRole("button", { name: "Strike through" }).click();
    await expect(c.getByTestId("struck-note")).toContainText("kept in the record");
    await expect(c).toContainText("Oil on the filter housing");
    await expect(c.getByRole("button", { name: "Edit" })).toHaveCount(0);
  });

  test("attachments: a picture shows inline, a PDF is a card, a file over 25 MB is refused, sample files are labelled", async ({ page }) => {
    await as(page);
    await page.goto("/tickets/seed-2");
    const seeded = page.getByTestId("attachment");
    await expect(seeded.filter({ hasText: "capper-torque-screen.png" })).toContainText("Sample file");
    await expect(seeded.filter({ hasText: "plc-online-edit-note.pdf" })).toContainText("Sample file");
    await expect(page.getByRole("img", { name: /capper-torque-screen\.png/ })).toBeVisible();

    const composer = page.getByRole("form", { name: "Add a comment" });
    await composer.getByLabel("Attach files").setInputFiles({ name: "jam.png", mimeType: "image/png", buffer: PNG });
    await composer.getByLabel("Attach files").setInputFiles({ name: "wiring.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 sample") });
    await expect(composer.getByTestId("attachment")).toHaveCount(2);
    await composer.getByLabel("Attach files").setInputFiles({ name: "huge.bin", mimeType: "application/octet-stream", buffer: Buffer.alloc(26 * 1024 * 1024) });
    await expect(composer.getByRole("alert")).toContainText("huge.bin is over 25 MB");
    await composer.getByLabel("Comment", { exact: true }).fill("Photo and wiring note");
    await composer.getByRole("button", { name: "Comment" }).click();
    const c = page.getByTestId("comment").filter({ hasText: "Photo and wiring note" });
    await expect(c.getByRole("img", { name: /jam\.png/ })).toBeVisible();
    await expect(c.getByTestId("attachment").filter({ hasText: "wiring.pdf" })).toBeVisible();
    // the thumbnail opens larger
    await c.getByRole("button", { name: /Enlarge picture jam\.png/ }).click();
    await expect(c.getByRole("button", { name: /Shrink picture jam\.png/ })).toBeVisible();
  });

  test("paste a picture into the comment box", async ({ page }) => {
    await as(page);
    await page.goto("/tickets/seed-3");
    const box = page.getByRole("form", { name: "Add a comment" }).getByLabel("Comment", { exact: true });
    await box.focus();
    await box.evaluate((el, b64) => {
      const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
      const dt = new DataTransfer();
      dt.items.add(new File([bytes], "pasted.png", { type: "image/png" }));
      el.dispatchEvent(new ClipboardEvent("paste", { clipboardData: dt, bubbles: true, cancelable: true }));
    }, PNG.toString("base64"));
    await expect(page.getByRole("form", { name: "Add a comment" }).getByTestId("attachment")).toHaveCount(1);
  });

  test("statuses: Waiting asks what for; Done closes as fixed; Close as duplicate needs the other ticket; Verified follows Done", async ({ page }) => {
    await as(page);
    await page.goto("/tickets/seed-8");
    const status = vis(page.getByRole("combobox", { name: "Status", exact: true }));
    await status.selectOption({ label: "Waiting" });
    const apply = vis(page.getByRole("button", { name: "Apply: Waiting" }));
    await expect(apply).toBeDisabled();
    await vis(page.getByRole("combobox", { name: "Waiting for" })).selectOption({ label: "Vendor" });
    await apply.click();
    await expect(heading(page)).toBeVisible();
    await expect(page.getByTestId("event").filter({ hasText: "Status: New → Waiting" })).toContainText("Waiting for vendor");
    await expect(vis(page.getByText("Waiting · Vendor")).first()).toBeVisible();

    await vis(page.getByRole("combobox", { name: "Close as" })).selectOption({ label: "Duplicate" });
    const dupBtn = vis(page.getByRole("button", { name: "Close as duplicate" }));
    await expect(dupBtn).toBeDisabled();
    await vis(page.getByRole("combobox", { name: "Duplicate of" })).selectOption({ index: 1 });
    await dupBtn.click();
    await expect(page.getByTestId("event").filter({ hasText: "→ Done" })).toContainText("Closed: duplicate");
    await expect(vis(page.getByText(/^Duplicate of #/))).toBeVisible();

    await vis(page.getByRole("button", { name: "Mark verified" })).click();
    await expect(page.getByTestId("event").filter({ hasText: "Done → Verified" })).toBeVisible();
    // Reopen: the closed reason goes away.
    await status.selectOption({ label: "In progress" });
    await expect(page.getByTestId("event").filter({ hasText: "Verified → In progress" })).toBeVisible();
    await expect(vis(page.getByText(/^Closed:/))).toHaveCount(0);
  });

  test("owner can be changed but there is always one; the side panel edits record who and when", async ({ page }) => {
    await as(page);
    await page.goto("/tickets/seed-5");
    const side = page.getByRole("complementary", { name: "Ticket details" });
    await expect(side.getByLabel("Owner", { exact: true }).locator("option[value='']")).toHaveCount(0);
    await side.getByLabel("Owner", { exact: true }).selectOption({ label: "Maria Gomez" });
    const pick = async (box: string, text: string, option: RegExp) => {
      await side.getByRole("combobox", { name: box, exact: true }).fill(text);
      await page.getByRole("listbox").getByRole("option", { name: option }).click();
    };
    await pick("Team", "Engin", /^Engineering/);
    await pick("Add a label", "PM", /^pm /);
    await side.getByLabel("How it is linked").selectOption({ label: "Caused by" });
    await pick("Link a ticket", "#1002", /^#1002 /);
    await side.getByRole("combobox", { name: "Link a ticket" }).fill("#9999");
    await expect(page.getByText("No ticket matches.")).toBeVisible();
    await page.keyboard.press("Escape");
    await side.getByRole("checkbox", { name: "Restricted" }).check();
    const events = page.getByTestId("event");
    await expect(events.filter({ hasText: "Owner is now Maria Gomez" })).toContainText("You");
    await expect(events.filter({ hasText: "Sent to Engineering" })).toBeVisible();
    await expect(events.filter({ hasText: "Labels: pm" })).toBeVisible();
    await expect(events.filter({ hasText: "Caused by #1002" })).toBeVisible();
    await expect(events.filter({ hasText: "Marked Restricted" })).toBeVisible();
    await expect(side.getByRole("list", { name: "Linked" }).getByRole("link", { name: /#1002/ })).toHaveAttribute("href", "/tickets/seed-2");
  });

  test("following: in-app updates show on the list and clear when read", async ({ page }) => {
    await as(page);
    await page.goto("/tickets");
    await expect(page.getByTestId("unread-count")).toHaveText("2");
    await expect(page.getByRole("region", { name: "Updates" })).toContainText("nothing is sent from the demo");
    await page.getByRole("region", { name: "Updates" }).getByRole("link", { name: "#1002" }).first().click();
    await expect(heading(page)).toContainText("#1002");
    await page.goto("/tickets");
    await expect(page.getByTestId("unread-count")).toHaveCount(0);
    await page.goto("/tickets/seed-3");
    const follow = page.getByRole("button", { name: /^Follow/ });
    await follow.click();
    await expect(page.getByRole("button", { name: /Following · stop/ })).toHaveAttribute("aria-pressed", "true");
  });
});

test.describe("new ticket and the whole flow", () => {
  test("stop -> ticket -> comment with a photo -> assigned -> in progress -> done -> verified", async ({ page }) => {
    await as(page);
    await page.goto("/tickets/new?from=stop&machine=mach-press&stop=inc-42&fault=E-101&minutes=45&cause=Worn%20encoder%20cable&cause_source=Stop%20inc-42%2C%20fix%20note&back=/incidents/inc-42");
    await expect(page.getByLabel("Title")).toHaveValue("Fault E-101 on Cap press");
    await expect(page.getByLabel("Machine")).toHaveValue("mach-press");
    await expect(page.getByLabel("Owner (accountable)")).toHaveValue("u-maria"); // the machine owner
    const carried = page.locator("dl[aria-label='Carried from the problem']");
    await expect(carried).toContainText("E-101");
    await expect(carried).toContainText("45 min");
    await expect(carried).toContainText("Worn encoder cable");
    await page.getByRole("button", { name: "Create ticket" }).click();
    await expect(page).toHaveURL(/\/tickets\/[^/]+$/);
    await expect(heading(page)).toContainText("#1013");
    await expect(page.getByTestId("source-link")).toHaveAttribute("href", "/incidents/inc-42");
    await expect(page.getByTestId("event").first()).toContainText("Created from Stop on Cap press · E-101");
    // Brief 200: routing fills it in. E-101 matches no fault rule, so the work order rule sends it to Maintenance, and the machine owner is Maria.
    await expect(page.getByTestId("routing-reason")).toContainText("Maintenance");
    await expect(page.getByTestId("routing-reason")).toContainText("Maria");
    await expect(page.getByTestId("event").filter({ hasText: "Routed to Maintenance" })).toBeVisible();
    await expect(page.getByRole("complementary", { name: "Ticket details" }).getByRole("list", { name: "Assignees" })).toContainText("Maria Gomez");

    const composer = page.getByRole("form", { name: "Add a comment" });
    await composer.getByLabel("Attach files").setInputFiles({ name: "encoder.png", mimeType: "image/png", buffer: PNG });
    await composer.getByLabel("Comment", { exact: true }).fill("Cable is frayed at the connector");
    await composer.getByLabel("Comment", { exact: true }).press("Control+Enter");
    await expect(page.getByTestId("comment").filter({ hasText: "frayed" }).getByRole("img", { name: /encoder\.png/ })).toBeVisible();

    const side = page.getByRole("complementary", { name: "Ticket details" });
    await side.getByRole("combobox", { name: "Add assignee" }).fill("Dev");
    await page.getByRole("listbox").getByRole("option", { name: /^Dev Patel/ }).click();
    await expect(page.getByTestId("event").filter({ hasText: /Assigned to .*Dev Patel/ }).first()).toBeVisible();
    const status = vis(page.getByRole("combobox", { name: "Status", exact: true }));
    await status.selectOption({ label: "In progress" });
    await status.selectOption({ label: "Done" });
    await expect(page.getByTestId("event").filter({ hasText: "In progress → Done" })).toContainText("Closed: fixed");
    await vis(page.getByRole("button", { name: "Mark verified" })).click();
    await expect(vis(page.getByText("Verified", { exact: true })).first()).toBeVisible();

    // It is on the list, closed, with the number everywhere.
    await page.goto("/tickets");
    await tab(page, "Closed").click();
    await expect(rows(page).filter({ hasText: "#1013" })).toContainText("Fault E-101 on Cap press");
    await expect(rows(page).filter({ hasText: "#1013" })).toContainText("Verified");
  });

  test("a ticket cannot be made without an owner or a title; Create more keeps the form", async ({ page }) => {
    await as(page);
    await page.goto("/tickets/new");
    await expect(page.getByRole("button", { name: "Create ticket" })).toBeDisabled();
    await page.getByLabel("Title").fill("Guard door sensor flickers");
    await expect(page.getByLabel("Owner (accountable)")).toHaveValue("me"); // no machine owner known: starts as you
    await expect(page.getByLabel("Owner (accountable)").locator("option[value='']")).toHaveCount(0);
    await page.getByLabel("Kind").selectOption({ label: "Controls check" });
    await page.getByRole("button", { name: /^More/ }).click();
    await page.getByLabel("Labels (optional)").fill("safety, PM");
    await page.getByLabel("Create more").check();
    await page.getByRole("button", { name: "Create ticket" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Made #1013" })).toBeVisible();
    await expect(page.getByLabel("Title")).toHaveValue("");
    await page.getByLabel("Title").fill("Second one");
    await page.getByLabel("Create more").uncheck();
    await page.getByRole("button", { name: "Create ticket" }).click();
    await expect(heading(page)).toContainText("#1014");
    await page.goto("/tickets");
    await page.getByRole("combobox", { name: "Kind" }).selectOption({ label: "Controls check (2)" }); // Create more keeps the kind
    await expect(rows(page)).toHaveCount(2);
    await expect(rows(page).filter({ hasText: "safety" })).toHaveCount(1);
  });

  test("old work-order links open the ticket: same id, and the prefill carries over", async ({ page }) => {
    await as(page);
    await page.goto("/work-orders/seed-3");
    await expect(page).toHaveURL(/\/tickets\/seed-3$/);
    await expect(heading(page)).toContainText("#1003");
    await page.goto("/work-orders/new?from=stop&machine=mach-press&fault=E-101");
    await expect(page).toHaveURL(/\/tickets\/new\?from=stop/);
    await expect(page.getByLabel("Title")).toHaveValue("Fault E-101 on Cap press");
    // The Maintenance entry still lists work orders, with their history.
    await page.goto("/work-orders");
    await expect(heading(page)).toHaveText("Work orders");
    await expect(rows(page).filter({ hasText: "#1001" })).toBeVisible();
    await expect(rows(page).filter({ hasText: "#1009" })).toHaveCount(0); // a quality hold is not a work order
  });

  test("older saved work orders are migrated to tickets with their history", async ({ page }) => {
    await as(page);
    await page.addInitScript(() => {
      if (window.localStorage.getItem("racklore.workorders.v1")) return;
      const P = { id: "u-dev", name: "Dev Patel" };
      window.localStorage.setItem("racklore.workorders.v1", JSON.stringify([{
        id: "old-1", number: "RL-0007", title: "Old gripper job", machine_id: "mach-robot", machine_name: "Palletizing robot", line_id: "line-a1", line_name: "Filler line 1",
        status: "assigned", priority: "high", assignee: P, due_on: null, created_at: "2026-12-01T08:00:00Z", created_by: P, updated_at: "2026-12-01T08:00:00Z",
        source: { kind: "manual", id: null, label: "Created here", href: null }, fault_code: null, stop_minutes: null, cause: null, cause_source: null,
        activity: [{ id: "x", at: "2026-12-01T08:00:00Z", by: P, text: "Created" }, { id: "y", at: "2026-12-01T09:00:00Z", by: P, text: "Note", note: "Pads ordered" }],
      }]));
    });
    await page.goto("/tickets");
    await expect(rows(page)).toHaveCount(1);
    await expect(rows(page).first()).toContainText("#1007");
    await expect(rows(page).first()).toContainText("Work order");
    await expect(rows(page).first()).toContainText("To do");
    await rows(page).first().getByRole("link").click();
    await expect(page.getByTestId("comment")).toContainText("Pads ordered");
  });
});

test.describe("my work and phone @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("my work: tickets assigned to me, overdue first, with big targets and a reason in each choice", async ({ page }) => {
    await as(page, "maintenance");
    await page.goto("/my-work");
    const list = page.getByRole("list", { name: "Tickets assigned to me" });
    const items = list.getByTestId("my-order");
    await expect(items).toHaveCount(2);
    await expect(items.nth(0)).toContainText("#1001");
    await expect(items.nth(0)).toContainText("Overdue");
    await expect(items.nth(1)).toContainText("#1002");
    await expect(items.nth(1)).toContainText("Due today");
    for (const el of [items.nth(0).getByRole("link"), items.nth(0).getByRole("combobox")]) {
      expect((await el.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    }
    await items.nth(1).getByRole("combobox").selectOption({ label: "Done: Fixed" });
    await expect(items).toHaveCount(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });

  test("the list and the ticket page fit a phone: no sideways scroll, big targets, photo from the camera input", async ({ page }) => {
    await as(page);
    await page.goto("/tickets");
    await expect(rows(page)).toHaveCount(11);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    for (const tabEl of [tab(page, "Open"), tab(page, "Closed")]) expect((await tabEl.boundingBox())!.height).toBeGreaterThanOrEqual(36);
    await openTicket(page, "#1002");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    const composer = page.getByRole("form", { name: "Add a comment" });
    const cam = composer.getByLabel("Take a photo");
    await expect(cam).toHaveAttribute("capture", "environment");
    await expect(cam).toHaveAttribute("accept", "image/*");
    for (const name of ["Attach files", "Take a photo"]) {
      expect((await composer.locator("button", { hasText: name }).boundingBox())!.height).toBeGreaterThanOrEqual(44);
    }
    await cam.setInputFiles({ name: "shot.png", mimeType: "image/png", buffer: PNG });
    await composer.getByLabel("Comment", { exact: true }).fill("From my phone");
    await composer.getByRole("button", { name: "Comment" }).click();
    await expect(page.getByTestId("comment").filter({ hasText: "From my phone" }).getByRole("img", { name: /shot\.png/ })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    // the side panel is reachable below the timeline
    await expect(page.getByRole("complementary", { name: "Ticket details" }).getByLabel("Owner", { exact: true })).toBeVisible();
  });
});
