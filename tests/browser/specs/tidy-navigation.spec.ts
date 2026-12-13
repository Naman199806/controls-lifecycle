import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 143: Plant › Line › Machine › Component, the answer first. In mock mode:
 * line Overview answers its question in one sentence with at most three key numbers, details closed ->
 * Equipment: pick a machine, see it beside the tree with its components -> Work: one list, chips filter it ->
 * machine Now -> History filtered by kind -> an old URL still opens under More -> a stop shows the chain it belongs to.
 * The file name ends in navigation.spec.ts so the lead-owned playwright config's mock project picks it up.
 */
const LINE = { id: "line-a1", name: "Filler line 1" };
const visible = { visible: true } as const;
const main = (page: Page) => page.getByRole("main");

test.describe("tidy pages (brief 143)", () => {
  test("line: answer first, at most three key numbers, everything else under Show details", async ({ page }) => {
    await page.goto(`/lines/${LINE.id}`);
    await expect(page.getByRole("heading", { level: 1, name: `How is ${LINE.name} doing this week?` })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Line sections" }).filter(visible).getByRole("link")).toHaveText(["Overview", "Equipment", "Work", "Improve", "Handover", "Line main"]);
    const answer = page.locator("[data-answer]").filter(visible);
    await expect(answer).toContainText("417 minutes lost to stops in the pilot, 2 Nov to 1 Dec, down from 731 in the 30 days before the pilot, 3 Oct to 1 Nov.");
    await expect(page.locator("[data-key-number]").filter(visible)).toHaveCount(3);
    await expect(main(page).getByRole("link", { name: "Log a stop" }).first()).toBeVisible();
    await expect(main(page).getByTestId("dt-line-open-stops")).toContainText("Filler PLC cell faulted: infeed jam");
    await expect(main(page).getByRole("region", { name: "Biggest loss" })).toContainText("Nothing open on Cap press for this yet.");
    // The OEE cockpit is still there, one click away.
    await expect(page.getByRole("region", { name: "Line cockpit" }).filter(visible)).toHaveCount(0);
    await page.locator("details[data-details] > summary").filter({ hasText: "Show details" }).filter(visible).click();
    await expect(page.getByRole("region", { name: "Line cockpit" }).filter(visible)).toBeVisible();
  });

  test("equipment: the machine tree and the selected machine side by side, components below it", async ({ page }) => {
    await page.goto(`/lines/${LINE.id}/equipment`);
    await expect(page.getByRole("heading", { level: 1, name: `Which machines on ${LINE.name} need attention?` })).toBeVisible();
    const tree = page.getByRole("tree", { name: `${LINE.name} equipment` }).filter(visible);
    await expect(tree.getByRole("treeitem").filter({ has: page.getByRole("button") })).toHaveCount(3);
    await tree.getByRole("button", { name: /Cap press/ }).click();
    await expect(page).toHaveURL(/\?machine=mach-press$/);
    const panel = main(page).getByRole("region", { name: "Cap press" });
    await expect(panel.getByRole("link", { name: "Open machine" })).toHaveAttribute("href", "/machines/mach-press");
    await expect(panel.getByRole("link", { name: "History" })).toHaveAttribute("href", "/machines/mach-press/history");
    await tree.getByRole("button", { name: /Filler PLC cell/ }).click();
    await expect(main(page).getByRole("region", { name: "Filler PLC cell" }).getByRole("list", { name: "Components" }).getByRole("listitem")).toHaveCount(5);
  });

  test("work: one list for the line, filtered by chips", async ({ page }) => {
    await page.goto(`/lines/${LINE.id}/work`);
    await expect(page.getByRole("heading", { level: 1, name: `What needs doing on ${LINE.name}?` })).toBeVisible();
    const list = main(page).getByRole("region", { name: "Work on this line" }).getByRole("listitem");
    await expect(page.locator("[data-answer]").filter(visible)).toContainText(/\d+ open: 1 stop/);
    await expect(list.first()).toBeVisible();
    const all = await list.count();
    expect(all).toBeGreaterThan(2);
    await page.getByRole("button", { name: /^Mine/ }).click();
    await expect(page.getByRole("button", { name: /^Mine/ })).toHaveAttribute("aria-pressed", "true");
    await expect.poll(() => list.count()).toBeLessThan(all);
    await page.getByRole("button", { name: /^Mine/ }).click();
    await page.getByRole("combobox", { name: "Machine" }).selectOption({ label: "Cap press" });
    for (const row of await list.all()) await expect(row).toContainText("Cap press");
  });

  test("machine: Now answers first; History filters by kind; old URLs open under More; a stop shows its chain", async ({ page }) => {
    await page.goto("/machines/mach-filler");
    await expect(page.getByRole("heading", { level: 1, name: "Is Filler PLC cell running, and what needs doing?" })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Machine sections" }).filter(visible).getByRole("link")).toHaveText(["Now", "Record", "Parts and documents", "History"]);
    await expect(page.locator("[data-answer]").filter(visible)).toContainText(/stops? in the last 30 days|No stops in the last 30 days/);
    await expect(page.locator("[data-key-number]").filter(visible)).toHaveCount(3);
    await expect(main(page).getByRole("img", { name: /stops from|No stops from/ })).toBeVisible();
    await expect(main(page).getByRole("region", { name: "Ask about this machine" })).toContainText("AI suggestion · needs review");

    await page.getByRole("navigation", { name: "Machine sections" }).filter(visible).getByRole("link", { name: "History" }).click();
    const events = main(page).getByRole("list", { name: "Machine history" }).getByRole("listitem");
    await expect(events.first()).toBeVisible();
    const all = await events.count();
    await page.getByRole("group", { name: "Show only" }).getByRole("button", { name: /^Stops/ }).click();
    await expect.poll(() => events.count()).toBeLessThan(all);
    for (const e of await events.all()) await expect(e).toContainText("Stop");

    // Nothing was removed: an old URL opens, and the More tab names where it lives now.
    await page.goto(`/lines/${LINE.id}/engineering/fmea`);
    await expect(page.getByRole("button", { name: "More · FMEAs" })).toBeVisible();
    await page.goto("/machines/mach-filler/fault-trace");
    await expect(page.getByRole("button", { name: "More · PLC logic" })).toBeVisible();

    // A stop links up its chain: Plant › Line › Machine › the stop.
    await page.goto("/incidents/inc-demo-open");
    const crumbs = main(page).getByRole("navigation", { name: "Breadcrumb" });
    await expect(crumbs.getByRole("link", { name: "Akron Assembly" })).toHaveAttribute("href", "/plants/plant-akron");
    await expect(crumbs.getByRole("link", { name: LINE.name })).toHaveAttribute("href", `/lines/${LINE.id}`);
    await expect(crumbs.getByRole("link", { name: "Filler PLC cell" })).toHaveAttribute("href", "/machines/mach-filler");
  });

  test("phone: the line and machine tabs fit, nothing scrolls sideways", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    for (const path of [`/lines/${LINE.id}`, `/lines/${LINE.id}/equipment`, `/lines/${LINE.id}/work`, "/machines/mach-filler", "/machines/mach-filler/history"]) {
      await page.goto(path);
      await expect(page.locator("[data-page-question]").filter(visible)).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1), path).toBe(true);
    }
  });
});
