import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 278: pilot proof. Mock project (offline web build, synthetic sample). Named so the existing `go-live` testMatch
 * picks it up. The scorecard shows minutes recovered per line with flagged weeks and a plain-words confidence statement;
 * a plant manager approves or disputes each line, approved numbers lock with a verified audit trail; the case-study draft
 * uses approved numbers only, is anonymous by default and has blank quotes; the LOI pack leaves commercial terms blank.
 */

const PERSONA_KEY = "cl.persona.v1";
const URL = "/go-live/pilot-proof";

async function open(page: Page) {
  await page.addInitScript(([pk]) => {
    if (window.sessionStorage.getItem("cl.test.seeded")) return;
    window.localStorage.setItem(pk, JSON.stringify({ persona: "controls", home_line_id: "line-a1" }));
    window.sessionStorage.setItem("cl.test.seeded", "1");
  }, [PERSONA_KEY] as const);
  await page.goto(URL);
  await expect(page.getByRole("heading", { name: "Pilot proof" })).toBeVisible();
}

const card = (page: Page, name: string) => page.getByLabel(`${name} scorecard`).filter({ visible: true });

test.describe("pilot proof scorecard and sign-off @ 1440", () => {
  test("numbers, flagged weeks and the confidence statement", async ({ page }) => {
    await open(page);
    await expect(page.getByText("Sample data").first()).toBeVisible();
    await expect(card(page, "Filler 2").getByTestId("recovered")).toHaveText("270.0");
    await expect(card(page, "Filler 2").getByTestId("confidence")).toContainText("Moderate: 6 clean weeks and 18 pilot stops");
    const capper = card(page, "Capper 1");
    await expect(capper.locator('[data-week="2"]')).toContainText("Production volume per day was +50%");
    await expect(capper.locator('[data-week="3"]')).toContainText("Line down 2 days for other reasons");
    await expect(capper.locator("[data-clean=false]")).toHaveCount(2);
    await expect(card(page, "Labeler 3").getByTestId("recovered")).toHaveText("No number yet");
    await expect(card(page, "Labeler 3").getByRole("button", { name: "Approve these numbers" })).toBeDisabled();
    await card(page, "Filler 2").getByText("How we got this number").click();
    await expect(card(page, "Filler 2").getByText(/Headline: sum of clean weeks = 270.0 min/)).toBeVisible();
  });

  test("approve needs a name; approved numbers lock and survive a reload; dispute needs a comment", async ({ page }) => {
    await open(page);
    const filler = card(page, "Filler 2");
    await filler.getByRole("button", { name: "Approve these numbers" }).click();
    await expect(filler.getByText("Say who you are and your role.")).toBeVisible();
    await filler.getByLabel("Your name").fill("Jo Example");
    await filler.getByLabel("Your role").fill("Plant manager");
    await filler.getByRole("button", { name: "Approve these numbers" }).click();
    await expect(filler.getByTestId("locked-note")).toContainText("Approved by Jo Example, Plant manager");
    await expect(filler.getByTestId("locked-note")).toContainText("Audit trail verified");
    await expect(filler.getByRole("button", { name: "Dispute" })).toHaveCount(0);

    await page.reload();
    await expect(card(page, "Filler 2").getByTestId("locked-note")).toBeVisible();

    const capper = card(page, "Capper 1");
    await capper.getByLabel("Your name").fill("Jo Example");
    await capper.getByLabel("Your role").fill("Plant manager");
    await capper.getByRole("button", { name: "Dispute" }).click();
    await expect(capper.getByText("Say what is wrong with the numbers when you dispute them.")).toBeVisible();
    await capper.getByLabel("Comment").fill("Week 3 had a rebuild we did not flag");
    await capper.getByRole("button", { name: "Dispute" }).click();
    await expect(capper).toHaveAttribute("data-state", "disputed");
    await capper.getByText(/Audit trail/).click();
    await expect(capper.getByTestId("audit")).toContainText("dispute. Week 3 had a rebuild");
  });

  test("case study: approved only, anonymous by default, blank quotes; LOI pack: blank terms", async ({ page }) => {
    await open(page);
    await page.getByRole("tab", { name: /Case-study draft/ }).click();
    await expect(page.getByText("No approved lines yet")).toBeVisible();

    await page.getByRole("tab", { name: /Scorecard/ }).click();
    const filler = card(page, "Filler 2");
    await filler.getByLabel("Your name").fill("Jo Example");
    await filler.getByLabel("Your role").fill("Plant manager");
    await filler.getByRole("button", { name: "Approve these numbers" }).click();

    await page.getByRole("tab", { name: /Case-study draft/ }).click();
    const preview = page.getByLabel("Case-study preview").filter({ visible: true });
    await expect(preview).toContainText("A pilot plant: pilot results (draft)");
    await expect(preview).toContainText("270.0 minutes recovered over 6 clean weeks");
    await expect(preview).not.toContainText("Sample Plant");
    await expect(preview).not.toContainText("Filler 2");
    await expect(preview).not.toContainText("Capper 1");
    expect(await preview.getByText(/Quote: to be written by the customer/).count()).toBe(3);
    const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download PDF" }).filter({ visible: true }).click()]);
    expect(dl.suggestedFilename()).toBe("pilot-case-study-draft.pdf");
    await page.getByLabel("Show the customer name and line names").check();
    await expect(preview).toContainText("Sample Plant: pilot results (draft)");
    await expect(preview).toContainText("Filler 2");

    await page.getByRole("tab", { name: "LOI pack" }).click();
    const loi = page.getByLabel("LOI pack preview").filter({ visible: true });
    await expect(loi).toContainText("Price: ____");
    await expect(loi).toContainText("Term of the agreement: ____");
    await expect(loi).toContainText("Lines whose numbers the plant manager approved: target 3 of 3; found so far 1 of 3.");
    await page.getByLabel("Target for minutes recovered").fill("300 per month");
    await expect(loi).toContainText("target 300 per month; found so far 270.0 minutes, approved");
  });
});

test.describe("pilot proof @ 390", () => {
  test.use({ viewport: { width: 390, height: 844 } });
  test("no sideways scroll", async ({ page }) => {
    await open(page);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    expect(wide).toBe(false);
  });
});
