import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 366: a source whose clock is wrong is said on data health, the line, the connect page and the machine's card,
 * and a person can correct its numbers and undo it. Mock project: the sample answer is put in localStorage
 * (features/source-clock/api.ts). PICTURES=<folder> saves the pictures of the pull request.
 */
const SAMPLE = [{
  connection_id: "sample-wrapper", line_id: "line-a1", label: "Sample wrapper PLC", verdict: "behind", offset_s: 420,
  reason: null, hint: null, measured_at: null, machines: [{ id: "m-a1", name: "Sample wrapper" }], correction: null,
  residual_s: 420,
}];

async function behind(page: Page) {
  // Once per tab: a correction made in the test must survive the next page load.
  await page.addInitScript(([body]) => {
    if (!window.localStorage.getItem("racklore.sample.clock")) window.localStorage.setItem("racklore.sample.clock", body!);
  }, [JSON.stringify(SAMPLE)]);
}

async function fits(page: Page, name: string, width: number) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  if (process.env.PICTURES) {
    await page.waitForLoadState("networkidle");
    await page.screenshot({ path: `${process.env.PICTURES}/${name}-${width}.jpg`, type: "jpeg", quality: 75 });
  }
}

for (const [name, path] of [["data-health", "/lines/line-a1/data-health"], ["line", "/lines/line-a1"]] as const) {
  for (const width of [390, 768, 1440]) {
    test(`${name} says the clock is behind @ ${width}`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await behind(page);
      await page.goto(path);
      const note = page.getByTestId("clock-note");
      await expect(note).toContainText("this source's clock is behind by about 7 minutes");
      await expect(note).toContainText("Racklore never sets a clock.");
      await fits(page, name, width);
    });
  }
}

test("nothing is said when no clock is wrong", async ({ page }) => {
  await page.goto("/lines/line-a1/data-health");
  await expect(page.getByRole("heading").first()).toBeVisible();
  await expect(page.getByTestId("clock-note")).toHaveCount(0);
});

test("the warning is in Spanish for a Spanish reader", async ({ page }) => {
  await page.addInitScript(() => window.localStorage.setItem("rl.locale", "es"));
  await behind(page);
  await page.goto("/lines/line-a1");
  await expect(page.getByTestId("clock-note")).toContainText("atrasado unos 7 minutos");
});

for (const width of [390, 768, 1440]) {
  test(`the connect page corrects the numbers and undoes it @ ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.addInitScript(([body]) => {
      if (!window.localStorage.getItem("racklore.sample.clock")) window.localStorage.setItem("racklore.sample.clock", body!);
    }, [JSON.stringify([{ ...SAMPLE[0], connection_id: "conn-1" }])]);
    await page.goto("/settings/integrations/connections?id=conn-1");
    const panel = page.getByTestId("clock-panel");
    await expect(panel).toContainText("behind by about 7 minutes");
    await panel.scrollIntoViewIfNeeded();
    await fits(page, "connect", width);
    await expect(panel.getByLabel("Minutes to add")).toHaveValue("7");
    await panel.getByRole("button", { name: "Correct the numbers" }).click();
    await expect(panel.getByTestId("clock-correction")).toContainText("7 minutes later than the source says");
    await expect(panel.getByTestId("clock-correction")).toContainText("published reports keep their numbers");
    await panel.scrollIntoViewIfNeeded();
    await fits(page, "corrected", width);
    await panel.getByRole("button", { name: "Undo the correction" }).click();
    await expect(panel.getByRole("button", { name: "Correct the numbers" })).toBeVisible();
  });
}

test("the machine's card says it", async ({ page }) => {
  await behind(page);
  await page.goto("/lines/line-a1/map?machine=mach-filler");
  const note = page.getByTestId("clock-note").first();
  await expect(note).toContainText("behind by about 7 minutes");
  await note.scrollIntoViewIfNeeded();
  await fits(page, "machine-card", 1440);
});
