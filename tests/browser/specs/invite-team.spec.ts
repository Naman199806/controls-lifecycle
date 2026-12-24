import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 190, 330: invite the team, each with a job and a line. Mock project (offline web build): inviting people with
 * jobs, the accept page landing on that role's Home, resend and revoke.
 */

const form = (page: Page) => page.locator("main form");

async function invite(page: Page, emails: string, job: string, line?: string) {
  await form(page).getByRole("textbox", { name: /^Email/ }).fill(emails);
  await form(page).getByRole("combobox", { name: /^Job/ }).selectOption({ label: job });
  if (line) {
    const box = form(page).getByRole("combobox", { name: /^Line/ });
    const option = box.locator("option", { hasText: line });
    await expect(option).toHaveCount(1);                       // the lines load after the form
    await box.selectOption({ value: (await option.getAttribute("value"))! });
  }
  await page.getByRole("button", { name: /^Send invites?/ }).click();
}

const linkOf = (page: Page, email: string) => page.getByLabel(`Invite link for ${email}`, { exact: true });

test.describe("invite your team", () => {
  test("invite two people with different roles and see them in the team table", async ({ page }) => {
    await page.goto("/settings/team");
    await invite(page, "maria.plant@example.com", "Manager");
    await expect(linkOf(page, "maria.plant@example.com")).toBeVisible();
    await invite(page, "tom.fix@example.com, ines.line@example.com", "Technician", "Filler line 1");
    await expect(page.getByRole("button", { name: "Send invite", exact: true })).toBeDisabled();   // box cleared after success
    const table = page.getByRole("table").first();
    const maria = table.locator('[data-team-row="maria.plant@example.com"]');
    await expect(maria).toContainText("Manager");
    await expect(maria).toContainText("Invited user");
    await expect(maria).toContainText("Invited");
    const tom = table.locator('[data-team-row="tom.fix@example.com"]');
    await expect(tom).toContainText("Technician");
    await expect(tom).toContainText("Filler line 1");
    await expect(table.locator('[data-team-row="ines.line@example.com"]')).toContainText("Technician");
  });

  test("the accept page shows who, role and line, and lands on that role's Home", async ({ page }) => {
    await page.goto("/settings/team");
    await invite(page, "tom.fix@example.com", "Technician", "Filler line 1");
    const link = await linkOf(page, "tom.fix@example.com").inputValue();
    await page.goto(link);
    await expect(page.locator("[data-invite-role]")).toHaveText("Technician");
    await expect(page.locator("[data-invite-lines]")).toContainText("Filler line 1");
    await expect(page.locator("[data-invite-by]")).toHaveText(/\S/);
    await page.getByRole("button", { name: "Accept and join" }).click();
    await expect(page).toHaveURL(/\/my-work/);
    await expect(page.getByRole("combobox", { name: "Role" })).toHaveValue("maintenance");

    // Brief 230: Settings is not open to maintenance. The demo's plant manager (its admin) sees the new member.
    await page.goto("/settings/team");
    await expect(page.getByRole("heading", { name: "You don’t have access to Settings" })).toBeVisible();
    await page.getByRole("combobox", { name: "Role" }).selectOption("manager");
    await expect(page).toHaveURL(/\/$/);
    await page.goto("/settings/team");
    await expect(page.getByRole("table").first().locator('[data-team-row="tom.fix@example.com"]')).toHaveCount(1);
  });

  test("a plant manager invite lands on the plant scorecard", async ({ page }) => {
    await page.goto("/settings/team");
    await invite(page, "maria.plant@example.com", "Manager");
    const link = await linkOf(page, "maria.plant@example.com").inputValue();
    await page.goto(link);
    await expect(page.locator("[data-invite-role]")).toHaveText("Manager");
    await page.getByRole("button", { name: "Accept and join" }).click();
    await expect(page.locator("[data-role-home=manager]")).toBeVisible();
  });

  test("resend gives a new link; revoke removes the invite and kills the link", async ({ page }) => {
    await page.goto("/settings/team");
    await invite(page, "sam.late@example.com", "Supervisor");
    const first = await linkOf(page, "sam.late@example.com").inputValue();
    await page.getByRole("button", { name: "Resend invite to sam.late@example.com" }).click();
    await expect(linkOf(page, "sam.late@example.com")).not.toHaveValue(first);
    const second = await linkOf(page, "sam.late@example.com").inputValue();
    await expect(page.locator('[data-team-row="sam.late@example.com"]')).toHaveCount(1);

    await page.getByRole("button", { name: "Revoke invite for sam.late@example.com" }).click();
    await expect(page.locator('[data-team-row="sam.late@example.com"]')).toHaveCount(0);
    await expect(page.getByText("Revoked the invite for sam.late@example.com.")).toBeVisible();

    await page.goto(second);
    await page.getByRole("button", { name: "Accept and join" }).click();
    await expect(page.getByText(/invalid|revoked|expired/i).first()).toBeVisible();
  });

  test("an operator invite lands on their line: current stop and handover, never the file import list (brief 330)", async ({ page }) => {
    await page.goto("/settings/team");
    await invite(page, "opal.sample@example.com", "Operator", "Filler line 1");
    const link = await linkOf(page, "opal.sample@example.com").inputValue();
    await page.goto(link);
    await expect(page.locator("[data-invite-role]")).toHaveText("Operator");
    await page.getByRole("textbox", { name: /^Your name/ }).fill("Opal Sample");
    await page.getByRole("button", { name: "Accept and join" }).click();
    await expect(page).toHaveURL(/\/$/);
    const home = page.getByTestId("operator-home");
    await expect(home.getByRole("heading", { level: 1, name: "Filler line 1" })).toBeVisible();
    await expect(home.getByTestId("current-stop")).toBeVisible();
    await expect(home.getByTestId("handover-summary")).toBeVisible();
    await page.goto("/?empty=1");                                 // the sample company has its files; this asks for none
    await expect(page.getByTestId("operator-home")).toBeVisible();
    await expect(page.getByTestId("first-day")).toHaveCount(0);
    await page.getByTestId("operator-home").getByRole("link", { name: "Open the handover" }).click();
    await expect(page).toHaveURL(/\/shift$/);
    await expect(page.getByRole("heading", { name: /don.t have access/i })).toHaveCount(0);
  });
});
