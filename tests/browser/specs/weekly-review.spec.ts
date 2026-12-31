import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 212: the weekly line review. Mock project (offline web build, sample line). The page answers how the line did,
 * where the minutes went, what was fixed and whether it held; every figure links to its rows; the sample week is
 * labelled sample and "not yet trusted"; the frozen week lists what changed since the snapshot. Brief 241: the agenda
 * is built from data (each item names its rule), meeting mode has attendance, a timer per item, notes, decisions and
 * actions that become tickets, then the summary; carried-over actions close with a reason; it works on a TV and on a
 * phone; department and plant reviews use the same engine. The print view drops the app chrome.
 */

const TENANT_KEY = "cl.active-tenant.v1";
const PERSONA_KEY = "cl.persona.v1";
const ACME = "0193a000-0000-7000-8000-00000000acme";
const PAGE = "/lines/line-a1/review";

async function seeded(page: Page) {
  await page.addInitScript(([tk, pk, tenant]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona: "manager", home_line_id: "line-a1" }));
    window.localStorage.setItem(tk, tenant);
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [TENANT_KEY, PERSONA_KEY, ACME] as const);
}

const section = (page: Page, key: string) => page.locator(`[data-review-section="${key}"]`);

test.describe("the page @ 1440", () => {
  test("one page: KPIs with units and comparisons, top 5 losses, fixes, tickets, projects, book", async ({ page }) => {
    await seeded(page);
    await page.goto(PAGE);
    await expect(page.getByTestId("week-title")).toContainText("2026-W50");
    for (const key of ["availability", "performance", "quality", "oee"]) {
      const k = page.locator(`[data-kpi="${key}"]`);
      await expect(k).toBeVisible();
      await expect(k).toContainText("%");
      await expect(k).toContainText("vs last week");
      await expect(k).toContainText("4-week average");
      await expect(k).toContainText("ISO 22400-2");
      await expect(k.getByRole("link", { name: /Production rows and stops/ })).toHaveAttribute("href", /\/lines\/line-a1\/kpis\?from=2026-12-07/);
    }
    await expect(page.locator("[data-loss]")).toHaveCount(5);
    await expect(page.locator("[data-loss]").first()).toContainText("1.");
    await expect(page.locator("[data-loss]").first().getByRole("link", { name: /Stop rows with this reason/ })).toBeVisible();
    await expect(page.getByTestId("recovered-week")).toHaveText("+64 min");
    await expect(page.getByTestId("recovered-month")).toHaveText("+118 min");
    await expect(section(page, "fixes")).toContainText("#1042");
    await expect(page.locator("[data-team]")).toHaveCount(3);
    await expect(page.locator('[data-team="Controls"]')).toContainText("2");
    await expect(section(page, "projects")).toContainText("Past its due date");
    await expect(section(page, "book")).toContainText("Changeover steps after CIP");
  });

  test("honest numbers: sample data is labelled, the week is not yet trusted, 211 and 214 say coming soon", async ({ page }) => {
    await seeded(page);
    await page.goto(PAGE);
    await expect(page.getByText("Sample data", { exact: true }).first()).toBeVisible();
    await expect(page.getByText("Not yet trusted", { exact: true }).first()).toBeVisible();
    const trust = page.getByTestId("trust");
    await expect(trust).toHaveAttribute("data-state", "not_yet_trusted");
    await expect(trust).toContainText("Sample data: not from your plant");
    await expect(trust).toContainText("Reason coverage: coming soon");
    await expect(trust).toContainText("Data trust badges: coming soon");
  });

  test("a frozen week shows the snapshot and lists what changed since; an older week is live", async ({ page }) => {
    await seeded(page);
    await page.goto(PAGE);
    await expect(page.getByText(/^Frozen 2026-12-14/)).toBeVisible();
    const changed = page.getByTestId("changed");
    await expect(changed).toContainText("Changed since the snapshot");
    await expect(changed).toContainText("Downtime (min)");
    await expect(changed).toContainText("404 min");
    await expect(changed).toContainText("426 min");
    await page.getByRole("button", { name: "Earlier week" }).click();
    await expect(page).toHaveURL(/week=2026-11-30/);
    await expect(page.getByTestId("week-title")).toContainText("2026-W49");
    await expect(page.getByText(/^Live numbers: not frozen yet/)).toBeVisible();
    await expect(page.getByTestId("changed")).toHaveCount(0);
    await page.getByLabel("Pick a week").selectOption("2026-12-07");
    await expect(page.getByTestId("week-title")).toContainText("2026-W50");
  });

  test("the review is a tab of the line's Improve section", async ({ page }) => {
    await seeded(page);
    await page.goto(PAGE);
    await expect(page.getByRole("link", { name: "Weekly review" }).first()).toBeVisible();
  });
});

test.describe("the agenda and meeting mode @ 1440", () => {
  const openAgenda = async (page: Page) => {
    await seeded(page);
    await page.goto(PAGE);
    await page.getByRole("tab", { name: "Agenda and meeting" }).click();
    await expect(page.getByTestId("agenda")).toBeVisible();
  };

  test("the agenda comes from data: last week's actions first, each item names its rule, the owner reorders and adds", async ({ page }) => {
    await openAgenda(page);
    await expect(page.getByRole("list", { name: "Last week's actions" })).toContainText("Replace the infeed sensor");
    await expect(page.locator('[data-carried][data-state="late"]')).toHaveCount(1);
    const kinds = await page.locator("[data-item]").evaluateAll((els) => els.map((e) => e.getAttribute("data-item")));
    expect(kinds).toEqual(["kpis", "losses", "projects"]);
    await expect(page.locator('[data-item="losses"]')).toContainText("Why it is here: The 3 biggest losses of the week");
    await expect(page.locator('[data-item="losses"] [data-fact]')).toHaveCount(3);
    await expect(page.getByTestId("quiet")).toContainText("Overdue tickets");
    await page.getByRole("button", { name: "Move Top losses up" }).click();
    expect(await page.locator("[data-item]").evaluateAll((els) => els.map((e) => e.getAttribute("data-item")))).toEqual(["losses", "kpis", "projects"]);
    await page.getByLabel(/Add an item/).fill("Safety walk results");
    await page.getByRole("button", { name: "Add to the agenda" }).click();
    await expect(page.locator('[data-item="custom"]')).toContainText("Safety walk results");
    await page.getByRole("button", { name: "Skip" }).first().click();
    await expect(page.locator('[data-hidden="true"]')).toHaveCount(1);
  });

  test("last week's actions: done, or late and dropped with a reason that is kept", async ({ page }) => {
    await openAgenda(page);
    await page.getByRole("button", { name: "Drop it" }).click();
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByTestId("agenda").getByRole("alert")).toContainText("Say why");
    await page.getByLabel(/Why is it dropped/).fill("The line was retired");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.locator("[data-carried]")).toHaveAttribute("data-state", "dropped");
    await expect(page.locator("[data-carried]")).toContainText("Reason: The line was retired");
  });

  test("meeting mode: attendance, a timer per item, notes, a decision and an action that becomes a ticket, the summary", async ({ page }) => {
    await openAgenda(page);
    await page.getByTestId("start-meeting").click();
    const meeting = page.getByTestId("meeting");
    await expect(meeting).toBeVisible();
    await expect(page.getByTestId("meeting-title")).toHaveText("Who is here?");
    await meeting.getByRole("checkbox").nth(0).check();
    await meeting.getByRole("checkbox").nth(1).check();
    await meeting.getByLabel("Guest name").fill("Visitor Vic");
    await meeting.getByRole("button", { name: "Add guest" }).click();
    await expect(meeting).toContainText("Guests: Visitor Vic");
    await page.keyboard.press("ArrowRight");
    await expect(page.getByTestId("meeting-title")).toHaveText("Last week's actions");
    await meeting.getByRole("button", { name: "Mark done" }).click();
    await expect(meeting.locator("[data-carried]")).toHaveAttribute("data-state", "done");
    await page.keyboard.press("ArrowRight");                                   // KPIs against goals
    await page.keyboard.press("ArrowRight");                                   // Top losses
    await expect(page.getByTestId("meeting-title")).toHaveText("Top losses");
    const timer = meeting.getByRole("timer");
    await expect(timer).toContainText("left");
    await expect(timer).not.toContainText("3:59", { timeout: 4000 });          // it counts down
    await meeting.getByLabel("Notes for this item").fill("Jams cluster after changeover");
    const form = meeting.getByRole("form", { name: "Record a decision or an action" });
    await form.getByLabel(/What has to happen/).fill("Replace the infeed sensor");
    await form.getByRole("button", { name: /Add action/ }).click();
    await expect(form.getByRole("alert").first()).toContainText("owner");
    await expect(page.locator("[data-captured]")).toHaveCount(0);
    await form.getByLabel(/Owner/).selectOption({ index: 1 });
    await form.getByLabel(/Due/).fill(new Date(Date.now() + 7 * 86_400_000).toISOString().slice(0, 10));   // a fixed date goes past
    await form.getByRole("button", { name: /Add action/ }).click();
    await expect(page.locator('[data-captured="action"]')).toContainText("Replace the infeed sensor");
    await expect(page.getByTestId("meeting-title")).toHaveText("Top losses");  // typing never moved the screen
    await form.getByRole("radio", { name: "Decision" }).click();
    await form.getByLabel(/What was decided/).fill("Keep the old guard until March");
    await form.getByRole("button", { name: "Record decision" }).click();
    await expect(page.locator('[data-captured="decision"]')).toContainText("Keep the old guard");
    await page.keyboard.press("End");
    await expect(page.getByTestId("meeting-title")).toHaveText("Summary");
    const summary = meeting.getByTestId("summary");
    await expect(summary).toContainText("Jams cluster after changeover");
    await expect(summary).toContainText("Present:");
    await expect(summary.locator("[data-action]")).toHaveCount(1);
    await expect(summary.getByRole("button", { name: /Send the summary/ })).toBeDisabled();
    await meeting.getByRole("button", { name: "Close the meeting" }).click();
    await expect(summary).toContainText("Final");
    await summary.getByRole("button", { name: /Send the summary/ }).click();
    await expect(summary).toContainText("Sent ");
    await page.keyboard.press("Escape");
    await expect(meeting).toHaveCount(0);
    await expect(page.getByTestId("agenda")).toContainText("Closed");
  });

  test("arrow keys move between screens, typing in a field does not, Esc leaves", async ({ page }) => {
    await openAgenda(page);
    await page.getByTestId("start-meeting").click();
    const step = page.getByTestId("meeting-step");
    await expect(step).toHaveText(/Screen 1 of \d+/);
    await page.keyboard.press("ArrowRight");
    await expect(step).toHaveText(/Screen 2 of \d+/);
    await page.keyboard.press("ArrowLeft");
    await expect(step).toHaveText(/Screen 1 of \d+/);
    await page.keyboard.press("End");
    await expect(page.getByTestId("meeting-title")).toHaveText("Summary");
    await page.keyboard.press("Home");
    await expect(page.getByTestId("meeting-title")).toHaveText("Who is here?");
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("meeting")).toHaveCount(0);
  });

  test("the old review queue is a tab here", async ({ page }) => {
    await seeded(page);
    await page.goto(PAGE);
    await page.getByRole("tab", { name: "Needs review" }).click();
    await expect(page.getByRole("tabpanel")).toBeVisible();
  });
});

test.describe("meeting mode on a TV @ 1920", () => {
  test.use({ viewport: { width: 1920, height: 1080 } });

  test("big targets, big timer, nothing scrolls sideways", async ({ page }) => {
    await seeded(page);
    await page.goto(PAGE);
    await page.getByRole("button", { name: "Start meeting mode" }).click();
    await expect(page.getByTestId("meeting")).toBeVisible();
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowRight");
    const timer = page.getByRole("timer");
    await expect(timer).toBeVisible();
    expect(await timer.evaluate((e) => parseFloat(getComputedStyle(e).fontSize))).toBeGreaterThanOrEqual(20);
    const next = page.getByRole("button", { name: "Next screen" });
    expect((await next.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(60);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
    const title = page.getByTestId("meeting-title");
    expect(await title.evaluate((e) => parseFloat(getComputedStyle(e).fontSize))).toBeGreaterThanOrEqual(32);
  });
});

test.describe("department and plant reviews use the same engine @ 1440", () => {
  test("a plant review and a department review open their own agenda", async ({ page }) => {
    await seeded(page);
    await page.goto("/plant/plant-1/review");
    await expect(page.getByTestId("agenda")).toBeVisible();
    await expect(page.getByRole("button", { name: /Start meeting mode/ })).toBeVisible();
    await page.goto("/departments/npi/review?plant=plant-1");
    await expect(page.getByTestId("agenda")).toBeVisible();
    await page.goto("/departments/npi/review");
    await expect(page.getByText(/which plant it is for/)).toBeVisible();
  });
});

test.describe("print view @ 1440", () => {
  test("the PDF view drops the app chrome and the controls, and keeps every section", async ({ page }) => {
    await seeded(page);
    await page.goto(PAGE);
    await expect(page.getByTestId("week-title")).toBeVisible();
    await page.emulateMedia({ media: "print" });
    await expect(page.locator("[data-shell-chrome]").first()).toBeHidden();
    await expect(page.getByRole("button", { name: "Start meeting mode" })).toBeHidden();
    await expect(page.getByRole("button", { name: "Save as PDF" })).toBeHidden();
    for (const key of ["summary", "losses", "fixes", "tickets", "projects", "book", "actions"]) await expect(section(page, key)).toBeVisible();
    await expect(page.getByTestId("trust")).toBeVisible();
    await expect(page.getByTestId("week-title")).toContainText("2026-W50");
  });
});

test.describe("phone @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("the page and meeting mode fit with no sideways scroll", async ({ page }) => {
    await seeded(page);
    await page.goto(PAGE);
    await expect(page.getByTestId("week-title")).toBeVisible();
    const sideways = () => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(await sideways()).toBeLessThanOrEqual(1);
    await page.getByRole("button", { name: "Start meeting mode" }).click();
    await expect(page.getByTestId("meeting")).toBeVisible();
    expect(await sideways()).toBeLessThanOrEqual(1);
    const next = page.getByRole("button", { name: "Next screen" });
    const box = await next.boundingBox();
    expect(box?.height ?? 0).toBeGreaterThanOrEqual(44);
    await next.click();
    await expect(page.getByTestId("meeting-step")).toHaveText(/Screen 2 of \d+/);
    expect(await sideways()).toBeLessThanOrEqual(1);
  });
});
