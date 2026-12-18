import { expect, test, type Page } from "@playwright/test";
import { paint } from "./settle";

/**
 * Engineering projects (brief 124) in mock mode: the line's project list and plant roll-up, a new project linked to an
 * improvement proposal, a timeline with milestones (keyboard and screen-reader friendly: an ordered list with real
 * checkboxes), then "Mark done" shows the result check (headline, data window, source) and the payback.
 * The mock returns a fixed SAMPLE result and says so; the real numbers come from rules.project_impact on the API
 * (tests/e2e/test_projects.py). PROJECTS_SCREENSHOTS=1 also saves 1440 and 390 screenshots to docs/screenshots/124/.
 */
const SHOTS = process.env.PROJECTS_SCREENSHOTS === "1";
const shot = async (page: Page, name: string) => {
  if (!SHOTS) return;
  const vp = page.viewportSize() ?? { width: 1440, height: 900 };
  for (const [w, h, tag] of [[1440, 900, "desktop-1440"], [390, 844, "mobile-390"]] as const) {
    await page.setViewportSize({ width: w, height: h });
    await paint(page);
    await page.screenshot({ path: `../../docs/screenshots/124/${name}-${tag}.png`, fullPage: true });
  }
  await page.setViewportSize(vp);
};
const LINE = "/lines/line-a1/projects";

test.describe("engineering projects", () => {
  test("create, link, plan, mark done, see the proven result and payback", async ({ page }) => {
    await page.goto(LINE);
    await expect(page.getByRole("heading", { name: "Projects", level: 1 })).toBeVisible();
    const table = page.getByRole("table", { name: "Projects" });
    await expect(table).toContainText("Servo capper retrofit");
    await expect(table).toContainText("improved, +3.1 OEE points");
    await expect(table).toContainText("(over budget)");
    await expect(table).toContainText("(overdue)");
    await shot(page, "project-list");

    await page.getByLabel("Scope").selectOption("plant");
    await expect(table).toContainText("Labeller line 2");
    await page.getByLabel("Scope").selectOption("line");

    // a new project
    await page.getByLabel("Title", { exact: true }).fill("Servo starwheel retrofit");
    await page.getByRole("textbox", { name: "Owner", exact: true }).fill("Erin Walsh");
    await page.getByLabel("Budget", { exact: true }).fill("22000");
    await page.getByLabel("Baseline", { exact: true }).fill("70");
    await page.getByLabel("Target", { exact: true }).fill("73");
    await page.getByRole("button", { name: "Create project" }).click();
    await expect(table).toContainText("Servo starwheel retrofit");
    await table.getByRole("link", { name: "Servo starwheel retrofit" }).click();
    await expect(page.getByRole("heading", { name: "Servo starwheel retrofit", level: 1 })).toBeVisible();

    // link the improvement proposal (a reference, not a copy)
    await page.getByLabel("Link an item").selectOption({ label: "Improvement proposal: Servo capper drive" });
    await page.getByRole("button", { name: "Link", exact: true }).click();
    await expect(page.getByRole("region", { name: "Linked work" })).toContainText("Servo capper drive");

    // timeline: an ordered list with real checkboxes
    await page.getByLabel("Milestone title").fill("Servo installed");
    await page.getByLabel("Milestone due date").fill("2026-12-20");
    await page.getByRole("button", { name: "Add milestone" }).click();
    const list = page.getByRole("list", { name: "Milestones timeline" });
    await expect(list).toContainText("Servo installed");
    await page.getByLabel("Servo installed done").click();
    await expect(list).toContainText("done 2026-");
    await page.getByLabel("Actual cost").fill("20000");
    await page.getByRole("button", { name: "Save cost" }).click();
    await expect(page.getByRole("region", { name: "Project facts" })).toContainText("$20,000 spent of $22,000");

    // done: the result and the payback, each with window and source
    await page.getByRole("button", { name: "Mark done and check the result" }).click();
    const result = page.getByRole("region", { name: "Result check" });
    await expect(result.getByTestId("result-headline")).toHaveText("improved, +3.1 OEE points");
    await expect(result.getByRole("term").first()).toContainText("Before: 2026-10-12 to 2026-11-09");
    await expect(result).toContainText("20 production days");
    await expect(result).toContainText("Source:");
    await expect(result.getByTestId("payback-line")).toContainText("Pays back in");
    await expect(page.getByRole("list", { name: "Update history" })).toContainText("Marked done on");
    await shot(page, "project-result");
  });

  test("keyboard: the milestone checkbox toggles with Space", async ({ page }) => {
    await page.goto("/lines/line-a1/projects/prj-guard");
    const box = page.getByLabel("Fixture machined done");
    await box.focus();
    await page.keyboard.press("Space");
    await expect(box).toBeChecked();
  });
});
