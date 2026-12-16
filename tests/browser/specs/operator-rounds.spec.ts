import { expect, test, type Page } from "@playwright/test";

/**
 * Operator rounds (brief 218), in mock mode: the due list on the phone, scanning the machine to start, limits and big
 * OK / Not OK buttons, a round done with no signal that sends later and raises tickets, compliance and repeating
 * findings on the line, and a new template going to approval. The sample round is made in features/rounds/mock.ts.
 */
const TOKEN = "rounds-spec-label-token-0001";

async function noOverflow(page: Page) {
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
  expect(wide, "the page must not scroll sideways").toBe(false);
}

/** A printed label on the cap press, as the sample floor app keeps it. */
async function withLabel(page: Page) {
  await page.addInitScript((token) => {
    window.localStorage.setItem("cl.mock-floor.v1", JSON.stringify({
      tags: [{ id: "tag-1", machine_id: "mach-press", machine_name: "Cap press", line_id: "line-a1", token, printed_at: null, revoked: false, revoked_at: null, created_at: new Date().toISOString() }],
      logs: [],
    }));
  }, TOKEN);
}

async function startByScan(page: Page) {
  await page.getByRole("button", { name: "Start Filler line daily care" }).click();
  await page.getByRole("textbox", { name: "Label code" }).fill(TOKEN);
  await page.getByRole("button", { name: "Open", exact: true }).click();
  await expect(page.getByTestId("checkpoint")).toHaveCount(3);
}

async function answerWithFinding(page: Page) {
  const checks = page.getByTestId("checkpoint");
  await checks.nth(0).getByRole("button", { name: "OK", exact: true }).click();
  await checks.nth(1).getByRole("textbox", { name: /Reading/ }).fill("4,9");
  await expect(checks.nth(1)).toContainText("5.5 to 7 bar");
  await expect(checks.nth(1)).toContainText("Not normal");
  await checks.nth(2).getByRole("button", { name: "Full" }).click();
}

test.describe("operator rounds", () => {
  test("phone: a round done with no signal waits, then sends and raises a ticket", async ({ page, context }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await withLabel(page);
    await page.goto("/floor/rounds");
    const due = page.getByTestId("due-round").filter({ hasText: "Filler line daily care" });
    await expect(due).toContainText("Due now");
    await noOverflow(page);
    await startByScan(page);

    await context.setOffline(true);
    await answerWithFinding(page);
    const ok = page.getByTestId("checkpoint").nth(0).getByRole("button", { name: "OK", exact: true });
    expect((await ok.boundingBox())!.height).toBeGreaterThanOrEqual(48);
    await noOverflow(page);
    await page.getByRole("textbox", { name: "Your name" }).fill("Sam Operator");
    // an abnormal reading is not sent without a note or a photo
    await page.getByRole("button", { name: "Finish and raise 1 ticket" }).click();
    await expect(page.getByTestId("checkpoint").nth(1)).toContainText("Add a note or a photo");
    await page.getByRole("textbox", { name: "What is wrong" }).fill("Regulator drifting");
    await page.getByRole("button", { name: "Finish and raise 1 ticket" }).click();

    await expect(page.getByTestId("round-saved")).toContainText("It is sent when there is a connection");
    await expect(page.getByTestId("round-sync")).toContainText("1 round waiting to send");
    await expect(due).toContainText("Done");

    await context.setOffline(false);
    await expect(page.getByTestId("round-sync")).toContainText("All rounds sent");
    await page.getByTestId("round-saved").getByRole("link", { name: /Ticket \d+/ }).click();
    await expect(page.getByText("Cap press: Air pressure (4.9 bar)").first()).toBeVisible();
  });

  test("a machine that is not on the round does not start it", async ({ page }) => {
    await page.goto("/floor/rounds");
    await page.getByRole("button", { name: "Start Filler line daily care" }).click();
    await page.getByRole("textbox", { name: "Label code" }).fill("a-label-nobody-ever-printed-000");
    await page.getByRole("button", { name: "Open", exact: true }).click();
    await expect(page.getByRole("alert").filter({ hasText: "Label not found" })).toBeVisible();
    await expect(page.getByTestId("checkpoint")).toHaveCount(0);
  });

  test("the floor home leads to the rounds", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/floor");
    await page.getByTestId("floor-rounds-tile").click();
    await expect(page.getByTestId("due-round").first()).toBeVisible();
  });

  test("tablet: compliance counts done, late and skipped, and a finding trend is linked to a ticket", async ({ page }) => {
    await page.setViewportSize({ width: 820, height: 1180 });
    await withLabel(page);
    await page.goto("/floor/rounds");
    await startByScan(page);
    await answerWithFinding(page);
    await page.getByRole("textbox", { name: "What is wrong" }).fill("Low again");
    await page.getByRole("textbox", { name: "Your name" }).fill("Sam Operator");
    await page.getByRole("button", { name: "Finish and raise 1 ticket" }).click();
    await expect(page.getByTestId("round-saved").getByRole("link", { name: /Ticket \d+/ })).toBeVisible();

    await page.goto("/lines/line-a1/rounds");
    const round = page.getByTestId("compliance-round").filter({ hasText: "Filler line daily care" });
    await expect(round).toContainText("Maintenance");
    await expect(round).toContainText("5 done · 1 late · 1 skipped");
    const trend = page.getByTestId("trend").filter({ hasText: "Cap press: Air pressure" });
    await expect(trend).toContainText("3 times");
    await trend.getByRole("combobox").selectOption({ index: 1 });
    await trend.getByRole("button", { name: "Link", exact: true }).click();
    await expect(trend.getByTestId("trend-link")).toBeVisible();
    await noOverflow(page);
  });

  test("a new round is a change request: it waits for approval before it reaches the floor", async ({ page }) => {
    await page.setViewportSize({ width: 820, height: 1180 });
    await page.goto("/lines/line-a1/rounds");
    await page.getByRole("button", { name: "Round templates" }).click();
    await page.getByRole("button", { name: "New round" }).click();
    await page.getByRole("textbox", { name: "Round name" }).fill("Press weekly lubrication");
    await page.getByRole("textbox", { name: "Check 1" }).fill("Grease the guide rails");
    await page.getByRole("textbox", { name: "Why this change" }).fill("Rails ran dry twice");
    await noOverflow(page);
    await page.getByRole("button", { name: "Send for approval" }).click();
    await expect(page.getByTestId("round-submitted")).toContainText("Sent for approval");
    await page.getByRole("button", { name: "Back to rounds" }).click();
    await expect(page.getByTestId("round-waiting")).toContainText("Press weekly lubrication");
    await expect(page.getByTestId("template").filter({ hasText: "Press weekly lubrication" })).toHaveCount(0);
  });
});
