import { expect, test } from "@playwright/test";

/**
 * Results a plant manager trusts (brief 184), on the offline mock build: Settings > Plan shows the pilot's answer in
 * one sentence, one chart, MTTR and stops, the "Is this fair?" box with every check showing (no click needed), the
 * stops behind a day or a number, the criteria below, and a one-page PDF. The demo line is synthetic, so it says
 * "Sample data". The real PDF's text (answer, fairness box, criteria) is covered by services/api/tests.
 */
test.describe("results a manager trusts", () => {
  test.beforeEach(({}, info) => {
    test.skip(info.project.name === "stack", "The plan page runs on the mock build only.");
  });

  test("the answer, the chart and the fairness box are on the screen without a click", async ({ page }) => {
    await page.goto("/settings/plan");
    const panel = page.getByTestId("results-panel");
    await expect(panel).toBeVisible();
    await expect(panel.getByText("Sample data", { exact: true })).toBeVisible();
    // One sentence, from impact-1 only: "<line> lost N fewer minutes in the pilot than in the 30 days before (P% less)."
    await expect(panel.getByTestId("results-answer")).toHaveText(/^.+ lost [\d,]+ (fewer|more) minutes in the pilot than in the 30 days before( \(\d+% (less|more)\))?\.$/);
    const chart = panel.getByTestId("results-chart");
    await expect(chart).toBeVisible();
    await expect(panel.getByTestId("results-legend").getByText(/Pilot starts \d+ \w+/)).toBeVisible();
    expect(await chart.locator("[data-day]").count()).toBe(60);
    await expect(panel.getByRole("button", { name: /^MTTR before [\d.]+ min\./ })).toBeVisible();
    await expect(panel.getByRole("button", { name: /^Stops in the pilot \d+\./ })).toBeVisible();

    // Every check the impact rule returns is listed, with Pass or Warning in words; nothing is collapsed.
    const fair = panel.getByTestId("results-fairness");
    await expect(fair.getByRole("heading", { name: "Is this fair?" })).toBeVisible();
    for (const key of ["min_sample", "equal_windows", "run_hours", "volume", "missing_end"]) {
      const row = fair.locator(`[data-check="${key}"]`);
      await expect(row).toBeVisible();
      await expect(row.getByText(/^(Pass|Warning)$/)).toBeVisible();
    }
    await expect(fair.getByText(/had no end time and are left out/)).toBeVisible();
    await expect(fair.getByText(/Production volume:.*(\+|-)\d+%/)).toBeVisible();
  });

  test("click a day or a number to see the stops behind it, each with a link", async ({ page }) => {
    await page.goto("/settings/plan");
    const panel = page.getByTestId("results-panel");
    await expect(panel.getByTestId("results-stops")).toHaveCount(0);

    await panel.getByRole("button", { name: /^Stops in the pilot 12\./ }).click();
    const stops = panel.getByTestId("results-stops");
    await expect(stops.getByRole("heading", { name: /stops in the pilot.*\(12\)/ })).toBeVisible();
    await expect(stops.getByRole("columnheader", { name: "Machine" })).toBeVisible();
    await expect(stops.getByRole("columnheader", { name: "Reason" })).toBeVisible();
    await expect(stops.getByRole("columnheader", { name: "Minutes" })).toBeVisible();
    expect(await stops.getByRole("row").count()).toBe(13);
    await expect(stops.getByRole("link", { name: /^Open the stop/ }).first()).toHaveAttribute("href", /^\/lines\/[^/]+\/kpis$/);

    // A day on the chart narrows the list to that day's stops.
    const busy = page.locator('[data-day="2026-11-02"]');
    await busy.click();
    await expect(stops.getByRole("heading", { name: /^Stops behind: 2 Nov/ })).toBeVisible();
    expect(await stops.getByRole("row").count()).toBeGreaterThanOrEqual(2);
    // Same click again closes it.
    await busy.click();
    await expect(panel.getByTestId("results-stops")).toHaveCount(0);
  });

  test("the criteria stay below, with their evidence and who confirmed them", async ({ page }) => {
    await page.goto("/settings/plan");
    const main = page.getByRole("main");
    await expect(main.getByRole("heading", { name: "Success criteria" })).toBeVisible();
    await expect(main.getByText(/confirmed by a person at the plant on/).first()).toBeVisible();
    await expect(main.getByText(/Line health report: 14 discontinued/)).toBeVisible();
    const panelBox = await page.getByTestId("results-panel").boundingBox();
    const critBox = await main.getByRole("heading", { name: "Success criteria" }).boundingBox();
    expect(critBox!.y).toBeGreaterThan(panelBox!.y + panelBox!.height - 1);
  });

  test("Results PDF downloads one page marked Sample data", async ({ page }) => {
    await page.goto("/settings/plan");
    const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Results PDF" }).click()]);
    expect(dl.suggestedFilename()).toBe("pilot-results.pdf");
    const stream = await dl.createReadStream();
    const chunks: Buffer[] = [];
    for await (const c of stream) chunks.push(c as Buffer);
    const pdf = Buffer.concat(chunks).toString("latin1");
    expect(pdf.startsWith("%PDF-")).toBe(true);
    expect((pdf.match(/\/Type \/Page /g) ?? []).length).toBe(1);
    for (const s of ["Sample data", "Is this fair?", "Success criteria agreed at the start", "fewer minutes in the pilot"]) expect(pdf).toContain(s);
  });
});
