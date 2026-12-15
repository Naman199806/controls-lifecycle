import { expect, test } from "@playwright/test";

/**
 * Brief 215, offline sample data: build a case study from a verified fix, refuse when the data is not trusted, anonymise,
 * send to the plant's named approver, approve (only that person), then export "Approved by <role> on <date>".
 */
test.beforeEach(async ({ page }) => {
  // Clear once per test (an init script runs on every navigation, so guard it).
  await page.addInitScript(() => { if (!window.sessionStorage.getItem("cs-cleared")) { window.localStorage.removeItem("racklore.case-studies.evidence.v1"); window.sessionStorage.setItem("cs-cleared", "1"); } });
});

test("build, anonymise, approve and export a case study", async ({ page }) => {
  await page.goto("/settings/case-studies/evidence");
  // Refuses where trusted data is short, and says how short.
  const refused = page.getByRole("listitem", { name: /Changeover retrofit/ });
  await expect(refused.getByRole("status")).toContainText("After window has 2 of the 5 trusted shifts needed");
  await expect(refused.getByRole("button", { name: "Build a case study" })).toHaveCount(0);
  await expect(page.getByRole("listitem", { name: /encoder cable/ }).getByRole("status")).toContainText("Before window has 0 of the 5");

  // Builds where it can, showing the windows, trust and reason coverage.
  const fix = page.getByRole("listitem", { name: /infeed sensor/ });
  await expect(fix).toContainText("18 trusted shifts before");
  await fix.getByRole("button", { name: "Build a case study" }).click();
  const card = page.locator("article[aria-label='Case study']");
  await expect(card).toContainText("over 6 weeks");
  await expect(card.getByRole("table", { name: "Comparison windows" })).toContainText("Trusted");
  await expect(card.getByRole("table", { name: "Comparison windows" })).toContainText("of downtime has a reason");
  await expect(card).not.toContainText("per year");

  // Anonymised by default: the plant's name in the words stops it, and so does a made-up number or a per-year claim.
  const summary = page.getByLabel("Summary");
  const original = await summary.inputValue();
  await summary.fill(`${original} Filler 2 at Harbor Beverage Co. improved.`);
  await expect(page.getByText(/names the plant or its equipment/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Send for approval" })).toBeDisabled();
  await summary.fill(`${original} That is 5000 minutes per year.`);
  await expect(page.getByText(/not a measured result|per-year figure/).first()).toBeVisible();
  await summary.fill(original);
  await page.getByLabel("Who at the plant approves it").fill("Pat Lee");
  await page.getByRole("button", { name: "Send for approval" }).click();
  const link = await page.getByLabel("Approval link").first().inputValue();
  expect(link).toContain("/settings/case-studies/approve/evidence?id=");

  // Not exportable before approval.
  await expect(page.getByRole("link", { name: /Export/ })).toHaveCount(0);

  // Only the named approver can approve.
  await page.goto(new URL(link).pathname + new URL(link).search);
  await page.getByLabel("Your name").fill("Sam Roe");
  await page.getByLabel("Your role").fill("Plant manager");
  await page.getByRole("button", { name: "Approve this case study" }).click();
  await expect(page.getByText("Only Pat Lee, the named approver, can approve this study.")).toBeVisible();
  await page.getByLabel("Your name").fill("Pat Lee");
  await page.getByRole("button", { name: "Approve this case study" }).click();
  await expect(page.getByRole("status")).toContainText("You approved this case study");

  // Export shows who approved, by role and date, and the anonymised name.
  await page.goto("/settings/case-studies/evidence");
  await page.getByRole("link", { name: /Export/ }).click();
  const out = page.locator("#case-study-page");
  await expect(out).toContainText(/Approved by Plant manager on /);
  await expect(out).toContainText("A manufacturing plant");
  await expect(out).not.toContainText("Harbor Beverage");
  await expect(out).not.toContainText("Pat Lee");
  await expect(page.getByRole("button", { name: "Download one-page PDF" })).toBeVisible();

  // Editing after approval voids it: back to a draft that the plant must approve again.
  await page.goto("/settings/case-studies/evidence");
  await page.getByRole("button", { name: "Edit again" }).click();
  await expect(page.getByRole("link", { name: /Export/ })).toHaveCount(0);
  await expect(page.getByText("Draft, private")).toBeVisible();
});

test("a named plant needs its own approval, and a logo is shown only when approved", async ({ page }) => {
  await page.goto("/settings/case-studies/evidence");
  await page.getByRole("listitem", { name: /infeed sensor/ }).getByRole("button", { name: "Build a case study" }).click();
  await page.getByLabel("How the study names the plant").selectOption("named");
  await page.getByLabel("Who at the plant approves it").fill("Pat Lee");
  await page.getByLabel("Plant logo").setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: Buffer.from("iVBORw0KGgo=", "base64") });
  await page.getByRole("button", { name: "Send for approval" }).click();
  const link = await page.getByLabel("Approval link").first().inputValue();
  await page.goto(new URL(link).pathname + new URL(link).search);
  await page.getByLabel("Your name").fill("Pat Lee");
  await page.getByLabel("Your role").fill("Operations director");
  await page.getByRole("button", { name: "Approve this case study" }).click();
  await expect(page.getByText(/tick the box to approve that/)).toBeVisible();
  await page.getByLabel(/I approve showing our plant/).check();   // name approved, logo not ticked
  await page.getByRole("button", { name: "Approve this case study" }).click();
  await page.goto("/settings/case-studies/evidence");
  await page.getByRole("link", { name: /Export/ }).click();
  const out = page.locator("#case-study-page");
  await expect(out).toContainText("Harbor Beverage Co. (sample)");
  await expect(out.getByRole("img")).toHaveCount(0);
});
