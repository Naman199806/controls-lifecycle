import { expect, test, type Page } from "@playwright/test";

/**
 * Brief 328: what a person cannot change is switched off and says who can. Mock project (offline web build, labelled
 * sample data): `sample-allowed` in localStorage stands in for the person's role.
 */

async function as(page: Page, allowed: string[]) {
  await page.addInitScript((list) => {
    window.localStorage.setItem("cl.persona.v1", JSON.stringify({ persona: "manager", home_line_id: "line-a1" }));
    window.localStorage.setItem("cl.active-tenant.v1", "0193a000-0000-7000-8000-00000000acme");
    window.localStorage.setItem("sample-allowed", JSON.stringify(list));
  }, allowed);
}

test("a company setting is switched off for a member, and says who can", async ({ page }) => {
  await as(page, ["tickets.create"]);
  await page.goto("/settings/security");
  await expect(page.getByText("Only owners and admins can change this.").first()).toBeVisible();
  await expect(page.getByRole("button", { name: /save retention/i })).toBeDisabled();
});

test("someone who may is shown no note", async ({ page }) => {
  await as(page, ["company.settings"]);
  await page.goto("/settings/security");
  await expect(page.getByRole("button", { name: /save retention/i })).toBeEnabled();
  await expect(page.locator("[data-needs]")).toHaveCount(0);
});

test("a member without a job is told they have floor work only and who can give them one", async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem("cl.persona.v1", JSON.stringify({ tenant_role: "member" }));
    window.localStorage.setItem("cl.active-tenant.v1", "0193a000-0000-7000-8000-00000000acme");
  });
  await page.goto("/settings/permissions");
  await expect(page.locator("[data-no-job]")).toContainText("floor work only");
  await expect(page.locator("[data-no-job]")).toContainText("can give you a job");
});

test("the company owner is never told to ask for a job", async ({ page }) => {
  await as(page, ["company.settings"]);
  await page.goto("/settings/permissions");
  await expect(page.getByRole("heading", { name: "Permissions", exact: true })).toBeVisible();
  await expect(page.locator("[data-no-job]")).toHaveCount(0);
});

