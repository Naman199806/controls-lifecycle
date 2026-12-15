import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 212: the weekly line review. Mock project (offline web build, sample line). The page answers how the line did,
 * where the minutes went, what was fixed and whether it held; every figure links to its rows; the sample week is
 * labelled sample and "not yet trusted"; the frozen week lists what changed since the snapshot; meeting mode shows one
 * section per screen with arrow keys and turns action items into tickets with an owner; the print view drops the app
 * chrome; the phone has no sideways scroll.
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
    await expect(changed).toContainText("Unplanned downtime (min)");
    await expect(changed).toContainText("404 min");
    await expect(changed).toContainText("426 min");
    await page.getByRole("button", { name: "Previous week" }).click();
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

test.describe("meeting mode @ 1440", () => {
  test("one section per screen, arrow keys move, Esc leaves", async ({ page }) => {
    await seeded(page);
    await page.goto(PAGE);
    await page.getByRole("button", { name: "Start meeting mode" }).click();
    const meeting = page.getByTestId("meeting");
    await expect(meeting).toBeVisible();
    await expect(page.getByTestId("meeting-step")).toHaveText("Screen 1 of 7");
    await expect(meeting.getByRole("heading", { level: 1 })).toHaveText("How did the line do?");
    await expect(meeting.locator("[data-kpi]")).toHaveCount(4);
    await page.keyboard.press("ArrowRight");
    await expect(page.getByTestId("meeting-step")).toHaveText("Screen 2 of 7");
    await expect(meeting.getByRole("heading", { level: 1 })).toHaveText("Where did the minutes go?");
    await expect(meeting.locator("[data-loss]")).toHaveCount(5);
    await expect(meeting.locator("[data-kpi]")).toHaveCount(0);
    await page.keyboard.press("ArrowLeft");
    await expect(page.getByTestId("meeting-step")).toHaveText("Screen 1 of 7");
    await page.keyboard.press("End");
    await expect(page.getByTestId("meeting-step")).toHaveText("Screen 7 of 7");
    await page.keyboard.press("Home");
    await expect(page.getByTestId("meeting-step")).toHaveText("Screen 1 of 7");
    await page.keyboard.press("Escape");
    await expect(meeting).toHaveCount(0);
  });

  test("an action item needs an owner, then becomes a ticket on the line", async ({ page }) => {
    await seeded(page);
    await page.goto(PAGE);
    await page.getByRole("button", { name: "Start meeting mode" }).click();
    await page.keyboard.press("End");
    const form = page.getByRole("form", { name: "Add an action item" });
    await form.getByLabel(/What has to happen/).fill("Replace the infeed sensor");
    await form.getByRole("button", { name: "Add action item" }).click();
    await expect(form.getByRole("alert")).toContainText("owner");
    await expect(page.locator("[data-action]")).toHaveCount(0);
    await form.getByLabel(/Owner/).selectOption({ index: 1 });
    await form.getByLabel("Due").fill("2026-12-18");
    await form.getByRole("button", { name: "Add action item" }).click();
    await expect(page.locator("[data-action]")).toHaveCount(1);
    await expect(page.locator("[data-action]").first()).toContainText("Replace the infeed sensor");
    await expect(page.locator("[data-action]").first().getByRole("link")).toHaveAttribute("href", /\/tickets\//);
    // typing in the form never moved the screen
    await expect(page.getByTestId("meeting-step")).toHaveText("Screen 7 of 7");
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
    await expect(page.getByTestId("meeting-step")).toHaveText("Screen 2 of 7");
    expect(await sideways()).toBeLessThanOrEqual(1);
  });
});
